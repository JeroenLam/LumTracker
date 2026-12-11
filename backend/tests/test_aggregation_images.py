"""Tests for the SSRF-hardened image cache (fully offline)."""

from __future__ import annotations

import asyncio
import hashlib
import os
from pathlib import Path

import httpx
import pytest

from lumtracker.aggregation.images import ImageCache, ImageFetchError, _default_resolver

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 16
AVIF = b"\x00\x00\x00\x1cftypavif" + b"\x00" * 16

PUBLIC = "93.184.216.34"


async def public_resolver(host: str) -> list[str]:
    return [PUBLIC]


def make(
    tmp_path: Path, handler: httpx.MockTransport | None = None, **kw: object
) -> tuple[ImageCache, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def default(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=JPEG)

    transport = handler or httpx.MockTransport(default)
    cache = ImageCache(
        tmp_path / "img",
        transport=transport,
        resolver=kw.pop("resolver", public_resolver),  # type: ignore[arg-type]
        **kw,  # type: ignore[arg-type]
    )
    return cache, seen


def recording(response: httpx.Response | bytes) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if isinstance(response, bytes):
            return httpx.Response(200, content=response)
        return response

    return httpx.MockTransport(handler), seen


@pytest.mark.parametrize(
    ("body", "ext"),
    [(JPEG, "jpg"), (PNG, "png"), (GIF, "gif"), (WEBP, "webp"), (AVIF, "avif")],
)
async def test_happy_path_types(tmp_path: Path, body: bytes, ext: str) -> None:
    transport, seen = recording(body)
    cache, _ = make(tmp_path, transport)
    url = "https://example.com/cover?id=1"
    rel = await cache.fetch(url)
    digest = hashlib.sha256(url.encode()).hexdigest()
    assert rel == f"{digest[:2]}/{digest}.{ext}"
    assert cache.path_for(rel).read_bytes() == body
    assert cache.exists(rel)
    # Pinned to the validated IP, original host preserved.
    assert seen[0].url.host == PUBLIC
    assert seen[0].headers["host"] == "example.com"
    assert seen[0].extensions["sni_hostname"] == "example.com"
    await cache.aclose()


async def test_host_header_keeps_port(tmp_path: Path) -> None:
    transport, seen = recording(JPEG)
    cache, _ = make(tmp_path, transport)
    await cache.fetch("http://example.com:8080/a.jpg")
    assert seen[0].headers["host"] == "example.com:8080"
    await cache.aclose()


async def test_cache_hit_no_network(tmp_path: Path) -> None:
    transport, seen = recording(PNG)
    cache, _ = make(tmp_path, transport)
    first = await cache.fetch("https://example.com/a")
    second = await cache.fetch("https://example.com/a")
    assert first == second
    assert len(seen) == 1
    await cache.aclose()


async def test_concurrent_single_download(tmp_path: Path) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.01)
        return httpx.Response(200, content=GIF)

    cache, _ = make(tmp_path, httpx.MockTransport(handler))
    results = await asyncio.gather(*(cache.fetch("https://example.com/x") for _ in range(5)))
    assert len(set(results)) == 1
    assert calls == 1
    await cache.aclose()


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/a.jpg",
        "file:///etc/passwd",
        "https://user:pw@example.com/a.jpg",
        "https://user@example.com/a.jpg",
        "https:///nohost",
        "https://example.com:notaport/a.jpg",
        "http://127.0.0.1/a.jpg",
        "http://10.0.0.5/a.jpg",
        "http://192.168.1.1/a.jpg",
        "http://169.254.169.254/latest/meta-data",
        "http://0.0.0.0/a.jpg",
        "http://224.0.0.1/a.jpg",
        "http://240.0.0.1/a.jpg",
        "http://[::1]/a.jpg",
        "http://[fe80::1]/a.jpg",
        "http://[fc00::1]/a.jpg",
        "http://[::ffff:127.0.0.1]/a.jpg",
        "http://[::ffff:10.0.0.1]/a.jpg",
    ],
)
async def test_refused_urls(tmp_path: Path, url: str) -> None:
    transport, seen = recording(JPEG)
    cache, _ = make(tmp_path, transport)
    with pytest.raises(ImageFetchError):
        await cache.fetch(url)
    assert seen == []
    await cache.aclose()


@pytest.mark.parametrize(
    "addresses", [["127.0.0.1"], [PUBLIC, "10.0.0.1"], ["::1"], ["::ffff:192.168.0.1"]]
)
async def test_hostname_resolving_private_refused(tmp_path: Path, addresses: list[str]) -> None:
    async def resolver(host: str) -> list[str]:
        return addresses

    transport, seen = recording(JPEG)
    cache, _ = make(tmp_path, transport, resolver=resolver)
    with pytest.raises(ImageFetchError, match="non-public"):
        await cache.fetch("https://evil.example/a.jpg")
    assert seen == []
    await cache.aclose()


async def test_resolver_edge_cases(tmp_path: Path) -> None:
    async def empty(host: str) -> list[str]:
        return []

    async def garbage(host: str) -> list[str]:
        return ["not-an-ip"]

    for resolver in (empty, garbage):
        cache, _ = make(tmp_path, resolver=resolver)
        with pytest.raises(ImageFetchError):
            await cache.fetch("https://example.com/a.jpg")
        await cache.aclose()


async def test_allow_private_hosts(tmp_path: Path) -> None:
    transport, seen = recording(JPEG)
    cache, _ = make(tmp_path, transport, allow_private_hosts=True)
    rel = await cache.fetch("http://127.0.0.1:9000/a.jpg")
    assert rel.endswith(".jpg")
    assert seen[0].url.host == "127.0.0.1"
    assert "sni_hostname" not in seen[0].extensions
    await cache.aclose()


async def test_ipv6_literal_allowed_when_public(tmp_path: Path) -> None:
    transport, seen = recording(JPEG)
    cache, _ = make(tmp_path, transport)
    await cache.fetch("https://[2606:4700::1111]/a.jpg")
    assert seen
    await cache.aclose()


async def test_ipv6_pinning(tmp_path: Path) -> None:
    async def resolver(host: str) -> list[str]:
        return ["2606:4700::1111"]

    transport, seen = recording(JPEG)
    cache, _ = make(tmp_path, transport, resolver=resolver)
    await cache.fetch("https://example.com/a.jpg")
    assert seen[0].url.host == "2606:4700::1111"
    assert seen[0].headers["host"] == "example.com"
    await cache.aclose()


async def test_redirect_followed_and_revalidated(tmp_path: Path) -> None:
    hosts: list[str] = []

    async def resolver(host: str) -> list[str]:
        hosts.append(host)
        return [PUBLIC]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers["host"] == "a.example":
            return httpx.Response(302, headers={"Location": "https://b.example/img.png"})
        return httpx.Response(200, content=PNG)

    cache, _ = make(tmp_path, httpx.MockTransport(handler), resolver=resolver)
    rel = await cache.fetch("https://a.example/start")
    assert rel.endswith(".png")
    assert hosts == ["a.example", "b.example"]
    await cache.aclose()


@pytest.mark.parametrize("location", ["http://169.254.169.254/x", "http://127.0.0.1/x"])
async def test_redirect_to_private_refused(tmp_path: Path, location: str) -> None:
    transport, seen = recording(httpx.Response(301, headers={"Location": location}))
    cache, _ = make(tmp_path, transport)
    with pytest.raises(ImageFetchError, match="non-public"):
        await cache.fetch("https://example.com/a")
    assert len(seen) == 1
    await cache.aclose()


async def test_redirect_to_private_hostname_refused(tmp_path: Path) -> None:
    async def resolver(host: str) -> list[str]:
        return ["10.1.1.1"] if host == "internal.example" else [PUBLIC]

    transport, _ = recording(httpx.Response(302, headers={"Location": "http://internal.example/"}))
    cache, _ = make(tmp_path, transport, resolver=resolver)
    with pytest.raises(ImageFetchError):
        await cache.fetch("https://example.com/a")
    await cache.aclose()


async def test_redirect_limit_and_missing_location(tmp_path: Path) -> None:
    transport, seen = recording(httpx.Response(302, headers={"Location": "/again"}))
    cache, _ = make(tmp_path, transport)
    with pytest.raises(ImageFetchError, match="too many redirects"):
        await cache.fetch("https://example.com/a")
    assert len(seen) == 4  # initial + 3 redirects
    await cache.aclose()

    transport, _ = recording(httpx.Response(302))
    cache, _ = make(tmp_path / "b", transport)
    with pytest.raises(ImageFetchError, match="Location"):
        await cache.fetch("https://example.com/a")
    await cache.aclose()


async def test_oversize_content_length(tmp_path: Path) -> None:
    transport, _ = recording(httpx.Response(200, headers={"Content-Length": "5000"}, content=JPEG))
    cache, _ = make(tmp_path, transport, max_bytes=1000)
    with pytest.raises(ImageFetchError, match="too large"):
        await cache.fetch("https://example.com/a")
    await cache.aclose()


async def test_oversize_streaming(tmp_path: Path) -> None:
    sent = 0

    async def body() -> object:
        nonlocal sent
        yield JPEG
        for _ in range(100):
            sent += 1
            yield b"\x00" * 1000

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body())  # type: ignore[arg-type]

    cache, _ = make(tmp_path, httpx.MockTransport(handler), max_bytes=2500)
    with pytest.raises(ImageFetchError, match="too large"):
        await cache.fetch("https://example.com/a")
    assert sent < 100
    assert _leftovers(cache.root) == []
    await cache.aclose()


def _leftovers(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()]


@pytest.mark.parametrize(
    "body",
    [b"<html><body>hi</body></html>", b"<svg xmlns='x'></svg>" * 3, b"", b"short", b"\x00" * 64],
)
async def test_non_image_refused(tmp_path: Path, body: bytes) -> None:
    transport, _ = recording(
        httpx.Response(200, headers={"Content-Type": "image/jpeg"}, content=body)
    )
    cache, _ = make(tmp_path, transport)
    with pytest.raises(ImageFetchError, match="supported image"):
        await cache.fetch("https://example.com/a")
    assert _leftovers(cache.root) == []
    await cache.aclose()


async def test_http_error_status(tmp_path: Path) -> None:
    transport, _ = recording(httpx.Response(404))
    cache, _ = make(tmp_path, transport)
    with pytest.raises(ImageFetchError, match="404"):
        await cache.fetch("https://example.com/a")
    await cache.aclose()


async def test_transport_error(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom secret")

    cache, _ = make(tmp_path, httpx.MockTransport(handler))
    with pytest.raises(ImageFetchError) as info:
        await cache.fetch("https://example.com/a")
    assert "secret" not in str(info.value)
    await cache.aclose()


async def test_midstream_error_leaves_no_partial(tmp_path: Path) -> None:
    async def body() -> object:
        yield JPEG
        raise httpx.ReadError("cut")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body())  # type: ignore[arg-type]

    cache, _ = make(tmp_path, httpx.MockTransport(handler))
    with pytest.raises(ImageFetchError):
        await cache.fetch("https://example.com/a")
    assert _leftovers(cache.root) == []
    await cache.aclose()


async def test_chunked_small_body_sniffed_at_end(tmp_path: Path) -> None:
    async def body() -> object:
        yield PNG[:5]
        yield PNG[5:]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body())  # type: ignore[arg-type]

    cache, _ = make(tmp_path, httpx.MockTransport(handler))
    rel = await cache.fetch("https://example.com/a")
    assert cache.path_for(rel).read_bytes() == PNG
    await cache.aclose()


async def test_tiny_valid_header_boundary(tmp_path: Path) -> None:
    async def body() -> object:
        yield GIF[:6]  # < 12 bytes, whole body: GIF header only
        yield b""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body())  # type: ignore[arg-type]

    cache, _ = make(tmp_path, httpx.MockTransport(handler))
    rel = await cache.fetch("https://example.com/a")
    assert rel.endswith(".gif")
    await cache.aclose()


async def test_path_for_traversal(tmp_path: Path) -> None:
    cache, _ = make(tmp_path)
    cache.root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.jpg").write_bytes(JPEG)
    os.symlink(outside, cache.root / "link")
    os.symlink(outside / "secret.jpg", cache.root / "file.jpg")
    for bad in [
        "../x",
        "ab/../../x",
        "/etc/passwd",
        "",
        ".",
        "link/secret.jpg",
        "file.jpg",
        "a\x00b",
    ]:
        with pytest.raises(ValueError):
            cache.path_for(bad)
        assert cache.exists(bad) is False
    (cache.root / "ab").mkdir()
    (cache.root / "ab" / "ok.jpg").write_bytes(JPEG)
    assert cache.path_for("ab/ok.jpg") == (cache.root / "ab" / "ok.jpg").resolve()
    assert cache.exists("ab/ok.jpg")
    assert not cache.exists("ab/missing.jpg")
    await cache.aclose()


async def test_aclose_closes_client(tmp_path: Path) -> None:
    cache, _ = make(tmp_path)
    await cache.aclose()
    with pytest.raises(RuntimeError):
        await cache.fetch("https://example.com/a")


async def test_default_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    loop = asyncio.get_running_loop()

    async def fake(host: str, port: object, **kw: object) -> list[tuple[object, ...]]:
        return [(0, 0, 0, "", ("1.2.3.4", 0)), (0, 0, 0, "", ("fe80::1%eth0", 0, 0, 0))]

    monkeypatch.setattr(loop, "getaddrinfo", fake)
    assert await _default_resolver("x") == ["1.2.3.4", "fe80::1"]

    async def fail(host: str, port: object, **kw: object) -> list[tuple[object, ...]]:
        raise OSError("nope")

    monkeypatch.setattr(loop, "getaddrinfo", fail)
    with pytest.raises(ImageFetchError):
        await _default_resolver("x")
