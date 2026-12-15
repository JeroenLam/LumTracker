"""Connectivity self-test for metadata providers: ``python -m lumtracker.providers.diagnose``.

Run it *inside the container* (``docker exec lumtracker python -m lumtracker.providers.diagnose``)
when a source times out. For every provider host it shows, step by step, where the time goes:

1. DNS: how long the lookup takes and which IPv4/IPv6 addresses come back,
2. TCP: a connection attempt to each address, so a dead IPv6 route is obvious,
3. HTTPS: a real request, with the time to the response headers and the status, plus the
   headers that identify who answered (``server``, ``cf-ray``, ``retry-after``).

It never prints configuration or credentials, and sends one small public request per host.
Pass provider names to limit the test, e.g. ``... diagnose jikan``.
"""

from __future__ import annotations

import asyncio
import socket
import sys
import time
from urllib.parse import urlsplit

import httpx

#: One cheap, public, unauthenticated URL per provider.
PROBES: dict[str, str] = {
    "jikan": "https://api.jikan.moe/v4/anime?q=spy&limit=1&sfw=true",
    # No Client ID is sent: a 4xx answer still proves DNS, TCP and TLS work.
    "mal": "https://api.myanimelist.net/v2/anime?q=spy&limit=1",
    "anilist": "https://graphql.anilist.co/",
    "mangadex": "https://api.mangadex.org/ping",
    "mangaupdates": "https://api.mangaupdates.com/v1/genres",
    "openlibrary": "https://openlibrary.org/search.json?q=dune&limit=1&fields=key",
    "tmdb": "https://api.themoviedb.org/3/configuration",
    "googlebooks": "https://www.googleapis.com/books/v1/volumes?q=dune&maxResults=1",
}
TCP_TIMEOUT = 8.0
HTTP_TIMEOUT = 25.0


def _fmt(seconds: float) -> str:
    return f"{seconds * 1000:.0f} ms" if seconds < 1 else f"{seconds:.1f} s"


async def check_dns(host: str, port: int = 443) -> list[tuple[int, str]]:
    """Resolve ``host``; prints the timing and returns ``(family, address)`` pairs."""
    began = time.monotonic()
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        print(f"  DNS   FAILED after {_fmt(time.monotonic() - began)}: {exc}")
        return []
    addrs: list[tuple[int, str]] = sorted({(int(i[0]), str(i[4][0])) for i in infos})
    v4 = [a for f, a in addrs if f == socket.AF_INET]
    v6 = [a for f, a in addrs if f == socket.AF_INET6]
    print(
        f"  DNS   ok in {_fmt(time.monotonic() - began)}: IPv4 {v4 or 'none'}, IPv6 {v6 or 'none'}"
    )
    return addrs


async def check_tcp(family: int, address: str, port: int = 443) -> bool:
    """Open a TCP connection to ``address`` on ``port``; prints the timing."""
    label = "IPv6" if family == socket.AF_INET6 else "IPv4"
    began = time.monotonic()
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(address, port, family=family), TCP_TIMEOUT
        )
    except TimeoutError:
        print(f"  TCP   {label} {address}: TIMED OUT after {_fmt(TCP_TIMEOUT)} (unreachable?)")
        return False
    except OSError as exc:
        print(f"  TCP   {label} {address}: FAILED after {_fmt(time.monotonic() - began)}: {exc}")
        return False
    writer.close()
    print(f"  TCP   {label} {address}: connected in {_fmt(time.monotonic() - began)}")
    return True


async def check_https(url: str) -> None:
    """Send one GET and report the time to the response headers."""
    began = time.monotonic()
    try:
        async with (
            httpx.AsyncClient(
                timeout=HTTP_TIMEOUT, headers={"User-Agent": "LumTracker-diagnose"}
            ) as client,
            client.stream("GET", url) as response,
        ):
            took = time.monotonic() - began
            ident = {
                k: response.headers[k]
                for k in ("server", "cf-ray", "retry-after", "content-type")
                if k in response.headers
            }
            print(f"  HTTPS HTTP {response.status_code} headers in {_fmt(took)} {ident}")
            if response.status_code >= 400:
                body = (await response.aread())[:200].decode("utf-8", "replace")
                print(f"        body: {body!r}")
    except httpx.TimeoutException as exc:
        print(
            f"  HTTPS {type(exc).__name__} after {_fmt(time.monotonic() - began)} "
            f"(limit {_fmt(HTTP_TIMEOUT)})"
        )
    except httpx.HTTPError as exc:
        print(f"  HTTPS {type(exc).__name__} after {_fmt(time.monotonic() - began)}: {exc}")


async def diagnose(names: list[str]) -> int:
    """Run the checks for ``names`` (all known providers when empty); returns an exit code."""
    unknown = [n for n in names if n not in PROBES]
    if unknown:
        print(f"unknown provider(s): {', '.join(unknown)}; known: {', '.join(PROBES)}")
        return 2
    for name in names or list(PROBES):
        url = PROBES[name]
        parts = urlsplit(url)
        host = parts.hostname or ""
        port = parts.port or (443 if parts.scheme == "https" else 80)
        print(f"{name} ({host})")
        addrs = await check_dns(host, port)
        for family, address in addrs:
            await check_tcp(family, address, port)
        await check_https(url)
    print(
        "\nReading the result: a TCP line that times out for IPv6 only means the container has no "
        "IPv6 route (disable IPv6 for the container or fix the route). If TCP works and HTTPS "
        "times out, the server accepted the connection but did not answer (Jikan/MyAnimeList "
        "overload). Slow DNS points at the resolver."
    )
    return 0


def main() -> None:
    """Entry point."""
    sys.exit(asyncio.run(diagnose(sys.argv[1:])))


if __name__ == "__main__":  # pragma: no cover
    main()
