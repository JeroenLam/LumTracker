"""Local image/cover cache.

Downloads remote images once into ``root`` and serves them by relative path. URLs come from
third-party metadata and must be treated as hostile, so every fetch is SSRF-hardened:
scheme/credential checks, DNS resolution with address-class filtering, manual redirect
handling (each hop re-validated), connection pinned to the validated IP, streaming size
limit, magic-byte content sniffing and atomic writes.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import ipaddress
import logging
import os
import socket
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

logger = logging.getLogger(__name__)

Resolver = Callable[[str], Awaitable[list[str]]]

MAX_REDIRECTS = 3
_CHUNK = 64 * 1024


class ImageFetchError(Exception):
    """An image could not be fetched or was refused (message is safe to log)."""


async def _default_resolver(host: str) -> list[str]:
    """Resolve ``host`` with the event loop's ``getaddrinfo``."""
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ImageFetchError("DNS resolution failed") from exc
    return [str(info[4][0]).split("%", 1)[0] for info in infos]


def _sniff_extension(head: bytes) -> str | None:
    """Return the file extension for supported image magic bytes, else ``None``."""
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"avif", b"avis"):
        return "avif"
    return None


def is_placeholder(head: bytes) -> bool:
    """True for a 1x1 GIF, which Open Library returns in place of a missing cover.

    It is a valid image, so it is refused explicitly: caching it would show a blank cover
    and hide the real one from any later source.
    """
    return head[:6] in (b"GIF87a", b"GIF89a") and head[6:10] == b"\x01\x00\x01\x00"


def _is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True when ``ip`` is a globally routable unicast address."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return not (
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


class ImageCache:
    """Content-addressed (sha256 of URL) on-disk image cache."""

    def __init__(
        self,
        root: Path,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Resolver | None = None,
        max_bytes: int = 10 * 1024 * 1024,
        timeout: float = 15.0,
        max_concurrency: int = 4,
        user_agent: str = "LumTracker",
        allow_private_hosts: bool = False,
    ) -> None:
        self.root = root
        self.max_bytes = max_bytes
        self.allow_private_hosts = allow_private_hosts
        self._resolver: Resolver = resolver or _default_resolver
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._inflight: dict[str, asyncio.Task[str]] = {}
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=timeout,
            headers={"User-Agent": user_agent},
            follow_redirects=False,
        )

    # -- public API ---------------------------------------------------------------

    async def fetch(self, url: str) -> str:
        """Ensure ``url`` is cached and return its path relative to ``root``."""
        key = hashlib.sha256(url.encode()).hexdigest()
        existing = self._existing(key)
        if existing is not None:
            return existing
        task = self._inflight.get(key)
        if task is None:
            task = asyncio.ensure_future(self._download(url, key))
            self._inflight[key] = task
            task.add_done_callback(lambda _t: self._inflight.pop(key, None))
        return await asyncio.shield(task)

    def path_for(self, relative: str) -> Path:
        """Absolute path for ``relative``; raises ``ValueError`` if it escapes ``root``."""
        if not relative or "\x00" in relative or Path(relative).is_absolute():
            raise ValueError("invalid image path")
        root = self.root.resolve()
        candidate = (root / relative).resolve()
        if candidate == root or not candidate.is_relative_to(root):
            raise ValueError("image path escapes cache root")
        return candidate

    def exists(self, relative: str) -> bool:
        """True when ``relative`` is a safe path to an existing file."""
        try:
            return self.path_for(relative).is_file()
        except ValueError:
            return False

    async def aclose(self) -> None:
        """Release the HTTP client."""
        await self._client.aclose()

    # -- internals ----------------------------------------------------------------

    def _existing(self, key: str) -> str | None:
        directory = self.root / key[:2]
        if directory.is_dir():
            for match in sorted(directory.glob(f"{key}.*")):
                if match.is_file():
                    return f"{key[:2]}/{match.name}"
        return None

    async def _validate(self, url: str) -> tuple[httpx.URL, str | None]:
        """Check ``url`` and return it plus the validated IP to connect to (if pinned)."""
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise ImageFetchError("unsupported URL scheme")
        if parts.username is not None or parts.password is not None:
            raise ImageFetchError("credentials in URL are not allowed")
        try:
            host = parts.hostname
            parts.port  # noqa: B018  (raises ValueError on a bad port)
        except ValueError as exc:
            raise ImageFetchError("invalid URL") from exc
        if not host:
            raise ImageFetchError("URL has no host")
        try:
            literal: str | None = str(ipaddress.ip_address(host))
        except ValueError:
            literal = None
        addresses = [literal] if literal else await self._resolver(host)
        if not addresses:
            raise ImageFetchError("host did not resolve")
        parsed = []
        for address in addresses:
            try:
                parsed.append(ipaddress.ip_address(address))
            except ValueError as exc:
                raise ImageFetchError("resolver returned an invalid address") from exc
        if not self.allow_private_hosts and not all(_is_public(ip) for ip in parsed):
            raise ImageFetchError("host resolves to a non-public address")
        return httpx.URL(url), str(parsed[0])

    @staticmethod
    def _pinned(url: httpx.URL, ip: str) -> tuple[httpx.URL, dict[str, str], dict[str, str]]:
        """Rewrite ``url`` to connect to ``ip`` while keeping Host header and SNI."""
        host = url.host
        netloc_ip = f"[{ip}]" if ":" in ip else ip
        if host == ip or host == netloc_ip.strip("[]"):
            return url, {}, {}
        port = f":{url.port}" if url.port is not None else ""
        pinned = url.copy_with(host=ip)
        headers = {"Host": f"{host}{port}"}
        return pinned, headers, {"sni_hostname": host}

    async def _download(self, url: str, key: str) -> str:
        async with self._semaphore:
            current = url
            for _hop in range(MAX_REDIRECTS + 1):
                target, ip = await self._validate(current)
                assert ip is not None
                pinned, headers, extensions = self._pinned(target, ip)
                request = self._client.build_request(
                    "GET", pinned, headers=headers, extensions=extensions
                )
                try:
                    response = await self._client.send(request, stream=True)
                except httpx.HTTPError as exc:
                    raise ImageFetchError(f"request failed: {type(exc).__name__}") from exc
                try:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise ImageFetchError("redirect without Location")
                        current = urljoin(current, location)
                        continue
                    if response.status_code != 200:
                        raise ImageFetchError(f"unexpected status {response.status_code}")
                    return await self._store(response, key)
                except httpx.HTTPError as exc:
                    raise ImageFetchError(f"download failed: {type(exc).__name__}") from exc
                finally:
                    await response.aclose()
            raise ImageFetchError("too many redirects")

    async def _store(self, response: httpx.Response, key: str) -> str:
        declared = response.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > self.max_bytes:
            raise ImageFetchError("image too large")
        directory = self.root / key[:2]
        directory.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=directory, prefix=f".{key}.", suffix=".tmp")
        tmp = Path(tmp_name)
        try:
            ext: str | None = None
            head = b""
            size = 0
            with os.fdopen(fd, "wb") as handle:
                async for chunk in response.aiter_bytes(_CHUNK):
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise ImageFetchError("image too large")
                    if ext is None:
                        head += chunk
                        if len(head) < 12:
                            continue
                        ext = _sniff_extension(head)
                        if ext is None:
                            raise ImageFetchError("not a supported image type")
                        if is_placeholder(head):
                            raise ImageFetchError("placeholder image (1x1 GIF); not cached")
                        handle.write(head)
                    else:
                        handle.write(chunk)
                if ext is None:
                    ext = _sniff_extension(head)
                    if ext is None:
                        raise ImageFetchError("not a supported image type")
                    if is_placeholder(head):
                        raise ImageFetchError("placeholder image (1x1 GIF); not cached")
                    handle.write(head)
            relative = f"{key[:2]}/{key}.{ext}"
            os.replace(tmp, self.root / relative)
            return relative
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink()  # noqa: ASYNC240  (tiny cleanup, must run during cancellation)
            raise
