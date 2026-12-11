"""Shared media-server helpers: URLs, client error mapping, pagination, titles, matching."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from lumtracker.integrations import SyncResult
from lumtracker.integrations.errors import IntegrationError
from lumtracker.integrations.mediaserver import (
    LibraryIndex,
    MediaServerClient,
    NotFound,
    RemoteWork,
    Report,
    normalise_title,
    optional_url,
    paginate,
    parse_datetime,
    split_ids,
    split_title_year,
    validate_http_url,
)
from lumtracker.models import MediaType
from mediaserver_helpers import Env

pytest_plugins = ["mediaserver_helpers"]


@pytest.mark.parametrize(
    "url",
    ["ftp://h", "http://", "http://u@h", "http://u:p@h", "http://h?x=1", "http://h#f", "h:80", ""],
)
def test_validate_rejects(url: str) -> None:
    with pytest.raises(ValueError):
        validate_http_url(url)


def test_validate_accepts_and_normalises() -> None:
    assert (
        validate_http_url(" https://nas.local:8920/jellyfin/ ") == "https://nas.local:8920/jellyfin"
    )
    assert (
        validate_http_url("http://192.168.1.5:32400") == "http://192.168.1.5:32400"
    )  # private is fine
    assert optional_url(None) is None and optional_url("  ") is None
    assert optional_url("http://a/") == "http://a"


def test_split_ids() -> None:
    assert split_ids(" a, b,,a ,c") == ["a", "b", "c"] and split_ids(None) == []


def test_parse_datetime() -> None:
    assert parse_datetime("2025-04-01T20:00:00.0000000Z") == datetime(2025, 4, 1, 20, tzinfo=UTC)
    assert parse_datetime("2025-04-01T20:00:00") == datetime(2025, 4, 1, 20, tzinfo=UTC)
    assert parse_datetime(1_743_537_600) == datetime(2025, 4, 1, 20, tzinfo=UTC)
    assert (
        parse_datetime("nonsense") is None
        and parse_datetime(None) is None
        and parse_datetime(True) is None
    )
    assert parse_datetime(10**30) is None


def test_titles() -> None:
    assert split_title_year("Dune (2021)") == ("Dune", 2021) and split_title_year("Dune") == (
        "Dune",
        None,
    )
    assert normalise_title("Amélie & the  Café!") == "amelie and the cafe"
    assert normalise_title("...") == ""


# -- client ----------------------------------------------------------------------------------


def client(handler: Any, base: str = "http://h/sub") -> MediaServerClient:
    return MediaServerClient(
        base,
        {"X-Token": "sekrit"},
        timeout_seconds=5,
        service="Thing",
        transport=httpx.MockTransport(handler),
    )


async def test_client_paths_with_colon_and_prefix() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=b"")

    c = client(handler)
    assert await c.request("GET", "/:/scrobble", {"key": 1}) is None
    assert seen == ["http://h/sub/:/scrobble?key=1"]
    await c.aclose()


@pytest.mark.parametrize(
    ("response", "exc", "text"),
    [
        (httpx.Response(401), IntegrationError, "rejected the credentials"),
        (httpx.Response(403), IntegrationError, "rejected the credentials"),
        (httpx.Response(404), NotFound, "HTTP 404"),
        (httpx.Response(307), IntegrationError, "redirect"),
        (httpx.Response(502), IntegrationError, "HTTP 502"),
        (httpx.Response(200, content=b"nope"), IntegrationError, "not JSON"),
    ],
)
async def test_client_error_mapping(
    response: httpx.Response, exc: type[Exception], text: str
) -> None:
    with pytest.raises(exc, match=text):
        await client(lambda r: response).request("GET", "/x")


async def test_client_network_errors_hide_details() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("secret-host failure")

    with pytest.raises(IntegrationError) as e:
        await client(refuse).request("GET", "/x")
    assert str(e.value) == "cannot reach Thing (ConnectError)"

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("x")

    with pytest.raises(IntegrationError, match="did not answer in time"):
        await client(slow).request("GET", "/x")


# -- pagination ------------------------------------------------------------------------------


async def test_paginate_stops_at_total_and_short_page() -> None:
    data = list(range(7))
    calls: list[int] = []

    async def fetch(start: int, size: int) -> tuple[list[dict[str, Any]], int | None]:
        calls.append(start)
        return [{"n": n} for n in data[start : start + size]], 7

    result = SyncResult()
    got = [i["n"] async for i in paginate(fetch, page_size=3, label="x", result=result)]
    assert got == data and calls == [0, 3, 6] and result.failed == 0


async def test_paginate_exact_multiple_without_total() -> None:
    async def fetch(start: int, size: int) -> tuple[list[dict[str, Any]], int | None]:
        return ([{"n": 1}] * size if start < 4 else []), None

    result = SyncResult()
    assert len([i async for i in paginate(fetch, page_size=2, label="x", result=result)]) == 4


async def test_paginate_is_bounded_and_warns() -> None:
    async def fetch(start: int, size: int) -> tuple[list[dict[str, Any]], int | None]:
        return [{"n": start + i} for i in range(size)], None

    result = SyncResult()
    got = [i async for i in paginate(fetch, page_size=10, label="Big", result=result, max_items=25)]
    assert len(got) == 25
    assert (
        result.failed == 1
        and "limit" in result.errors[0].message
        and result.errors[0].item == "Big"
    )


# -- matching --------------------------------------------------------------------------------


def work(title: str, kind: str = "series", year: int | None = None, **ids: str) -> RemoteWork:
    return RemoteWork(kind, "1", title, year, dict(ids))


async def index(env: Env) -> LibraryIndex:
    async with env.factory() as s:
        return await LibraryIndex.load(s, env.user_id)


async def test_matching_rules(env: Env) -> None:
    _, a = await env.seed("Severance", year=2022, ids={"tvdb": "371980", "tmdb": "95396"})
    _, b = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    _, c = await env.seed("Dune", kind=MediaType.MOVIE, year=1984, ids={"tmdb": "841"})
    _, d = await env.seed(
        "Heat", kind=MediaType.MOVIE, year=1995, aliases=["Heat (1995)", "Le Heat"]
    )
    await env.seed("Other", year=2000, in_library=False, ids={"tvdb": "5"})  # not in the library
    await env.seed("Anime", kind=MediaType.ANIME, year=2000, ids={"tvdb": "6"})  # not movie/series
    await env.seed("Yearless", year=None)
    await env.seed("Twin", year=2001)
    await env.seed("Twin", year=2001)
    idx = await index(env)
    assert len(idx.entry_ids) == 7
    m = idx.match
    assert (m(work("anything", tvdb="371980")).entry_id, m(work("x", tvdb="371980")).how) == (
        a,
        "id",
    )
    assert m(work("x", imdb="nope", tmdb="95396")).entry_id == a
    # TMDB ids are namespaced per kind: the series' tmdb id is not a movie id
    assert m(work("x", "movie", tmdb="95396")).how == "unmatched"
    assert m(work("DUNE", "movie", 2021)).entry_id == b
    assert m(work("Dune", "movie", 1984)).entry_id == c
    assert m(work("Dune", "movie")).how == "ambiguous"  # no year, two Dunes
    assert m(work("Dune (2021)", "movie")).entry_id == b  # year in the title
    assert m(work("Dune", "movie", 1999)).how == "unmatched"
    assert m(work("Heat", "movie", 1995, tmdb="1")).entry_id == d  # entry has no tmdb id: ok
    assert m(work("le heat!", "movie", 1995)).entry_id == d
    assert m(work("Dune", "movie", 2021, tmdb="999")).how == "unmatched"  # same name, other id
    assert m(work("Yearless", year=2010)).how == "title"
    assert m(work("Twin", year=2001)).how == "ambiguous"
    assert m(work("Anime", "series")).how == "unmatched"
    assert m(work("Other")).how == "unmatched"
    assert m(work("???")).how == "unmatched"
    assert m(work("Severance", "movie")).how == "unmatched"  # kinds do not mix


def test_report_dict_is_bounded() -> None:
    r = Report(unmatched_titles=[str(i) for i in range(50)])
    assert len(r.as_dict()["unmatched_titles"]) == 20
