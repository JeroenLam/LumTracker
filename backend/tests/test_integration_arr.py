"""Shared Servarr plumbing: URL/tag validation, the HTTP client and its error mapping."""

from __future__ import annotations

import logging

import httpx
import pytest

from arr_fakes import API_KEY, FakeServarr
from lumtracker.integrations.connectors._arr import (
    ArrAuthError,
    ArrChoices,
    ArrClient,
    ArrConfig,
    ArrError,
    ArrNotFound,
    normalize_base_url,
    parse_tag_ids,
)
from lumtracker.integrations.registry import load_builtin_integrations


def client(
    handler: httpx.MockTransport | FakeServarr, sleeps: list[float] | None = None
) -> ArrClient:
    transport = (
        handler if isinstance(handler, httpx.MockTransport) else httpx.MockTransport(handler)
    )

    async def sleep(seconds: float) -> None:
        if sleeps is not None:
            sleeps.append(seconds)

    cfg = ArrConfig(base_url="http://sonarr.lan:8989/", api_key=API_KEY)  # type: ignore[arg-type]
    return ArrClient(cfg, service="Sonarr", transport=transport, sleep=sleep)


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("http://nas:8989", "http://nas:8989"),
        ("  https://media.example.com/sonarr/ ", "https://media.example.com/sonarr"),
        ("http://192.168.1.5:7878///", "http://192.168.1.5:7878"),
        ("http://[fd00::5]:8989", "http://[fd00::5]:8989"),
    ],
)
def test_base_url_is_normalised(raw: str, clean: str) -> None:
    assert normalize_base_url(raw) == clean


@pytest.mark.parametrize(
    "raw",
    [
        "ftp://nas",
        "nas:8989",
        "//nas",
        "http://",
        "http://user:pw@nas:8989",
        "http://user@nas",
        "http://nas:99999",
        "http://nas:8989?apikey=x",
        "http://nas:8989/#frag",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "",
    ],
)
def test_bad_base_urls_are_rejected(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_base_url(raw)


def test_config_normalises_and_validates() -> None:
    cfg = ArrConfig(
        base_url="http://nas:8989/",
        api_key=API_KEY,  # type: ignore[arg-type]
        tags="3, 5;3",
        root_folder_path="",
    )
    assert cfg.base_url == "http://nas:8989" and cfg.tags == "3,5" and cfg.tag_ids == [3, 5]
    assert cfg.root_folder_path is None
    with pytest.raises(ValueError, match="tag ids"):
        ArrConfig(base_url="http://nas", api_key="k", tags="a,b")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ArrConfig(base_url="http://u:p@nas", api_key="k")  # type: ignore[arg-type]
    assert parse_tag_ids("") == [] and parse_tag_ids(" 1 , ,2") == [1, 2]


def test_choices_describe_and_problems() -> None:
    choices = ArrChoices(
        root_folders=["/tv/"],
        quality_profiles={1: "Any"},
        language_profiles={2: "English"},
        tags={3: "x"},
    )
    cfg = ArrConfig(
        base_url="http://nas",
        api_key="k",  # type: ignore[arg-type]
        root_folder_path="/tv",
        quality_profile_id=1,
        tags="3",
    )
    assert choices.problems(cfg, 2) == []
    assert "tv/" in choices.describe()["root_folders"]
    bad = ArrConfig(
        base_url="http://nas",
        api_key="k",  # type: ignore[arg-type]
        root_folder_path="/nope",
        quality_profile_id=9,
        tags="7",
    )
    problems = choices.problems(bad, 8)
    assert len(problems) == 4 and any("language profile 8" in p for p in problems)


async def test_key_goes_in_the_header_only_and_redirects_are_not_followed() -> None:
    api = FakeServarr("sonarr", "/api/v3/series")
    c = client(api)
    assert (await c.get("/api/v3/system/status"))["appName"] == "Sonarr"
    request = api.requests[0]
    assert request.headers["x-api-key"] == API_KEY
    assert API_KEY not in str(request.url)
    await c.aclose()

    seen: list[httpx.Request] = []

    def redirect(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(302, headers={"Location": "http://evil.example/steal"})

    c2 = client(httpx.MockTransport(redirect))
    with pytest.raises(ArrError, match="redirect") as exc:
        await c2.get("/api/v3/system/status")
    assert len(seen) == 1 and API_KEY not in str(exc.value)
    await c2.aclose()


async def test_base_path_is_kept() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json=[])

    cfg = ArrConfig(base_url="https://media.example/sonarr/", api_key=API_KEY)  # type: ignore[arg-type]
    c = ArrClient(cfg, service="Sonarr", transport=httpx.MockTransport(handler))
    await c.get_list("/api/v3/series", tvdbId=1)
    assert seen == ["https://media.example/sonarr/api/v3/series?tvdbId=1"]


@pytest.mark.parametrize(
    ("status", "exc", "text"),
    [
        (401, ArrAuthError, "rejected the API key"),
        (403, ArrAuthError, "rejected the API key"),
        (404, ArrNotFound, "HTTP 404"),
        (500, ArrError, "server error"),
        (503, ArrError, "server error"),
        (400, ArrError, "rejected the request"),
    ],
)
async def test_http_errors_are_mapped_without_the_key(
    status: int, exc: type[Exception], text: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text=f"oops {API_KEY}")

    c = client(httpx.MockTransport(handler))
    with pytest.raises(exc, match=text) as info:
        await c.get("/api/v3/x")
    assert API_KEY not in str(info.value)


async def test_validation_message_of_a_400_is_shown_and_scrubbed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400, json=[{"errorMessage": f"Path is invalid ({API_KEY})", "propertyName": "Path"}]
        )

    with pytest.raises(ArrError) as info:
        await client(httpx.MockTransport(handler)).get("/api/v3/x")
    assert "Path is invalid" in str(info.value) and API_KEY not in str(info.value)


async def test_timeouts_and_network_errors() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"refused for {API_KEY}", request=request)

    with pytest.raises(ArrError, match="did not answer in time"):
        await client(httpx.MockTransport(timeout)).get("/x")
    with pytest.raises(ArrError, match="cannot reach Sonarr \\(ConnectError\\)") as info:
        await client(httpx.MockTransport(refused)).get("/x")
    assert API_KEY not in str(info.value)


async def test_rate_limiting_is_retried_politely_then_reported() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200, json={"ok": True})

    sleeps: list[float] = []
    assert await client(httpx.MockTransport(handler), sleeps).get("/x") == {"ok": True}
    assert sleeps == [2.0, 2.0]

    def always(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "9999"})

    sleeps = []
    with pytest.raises(ArrError, match="rate limiting"):
        await client(httpx.MockTransport(always), sleeps).get("/x")
    assert sleeps == [30.0, 30.0]  # capped

    def junk(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"})

    sleeps = []
    with pytest.raises(ArrError):
        await client(httpx.MockTransport(junk), sleeps).get("/x")
    assert sleeps == [1.0, 2.0]


async def test_bad_bodies() -> None:
    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>login</html>")

    def empty(request: httpx.Request) -> httpx.Response:
        return httpx.Response(204)

    def obj(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"a": 1})

    with pytest.raises(ArrError, match="not JSON"):
        await client(httpx.MockTransport(html)).get("/x")
    assert await client(httpx.MockTransport(empty)).get("/x") is None
    with pytest.raises(ArrError, match="unexpected answer"):
        await client(httpx.MockTransport(obj)).get_list("/x")


async def test_queue_is_paginated_and_defensive() -> None:
    pages: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        pages.append(page)
        records = [{"id": i} for i in range((page - 1) * 2, page * 2)]
        return httpx.Response(
            200, json={"totalRecords": 5, "records": records + ["junk"][: page % 2]}
        )

    got = await client(httpx.MockTransport(handler)).queue()
    assert pages == [1, 2, 3] and len(got) == 6

    def empty(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"totalRecords": 9, "records": []})

    assert await client(httpx.MockTransport(empty)).queue() == []

    def wrong(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    with pytest.raises(ArrError, match="unexpected queue"):
        await client(httpx.MockTransport(wrong)).queue()


async def test_key_never_reaches_the_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    api = FakeServarr("sonarr", "/api/v3/series")
    api.status_for["/api/v3/boom"] = 500
    c = client(api)
    await c.get("/api/v3/system/status")
    with pytest.raises(ArrError):
        await c.get("/api/v3/boom")
    assert API_KEY not in caplog.text


def test_underscore_module_does_not_break_loading() -> None:
    loaded = load_builtin_integrations()
    assert "lumtracker.integrations.connectors._arr" in loaded
    from lumtracker.integrations import registered_integration_classes

    assert {"sonarr", "radarr"} <= set(registered_integration_classes())


def test_int_helper_is_defensive() -> None:
    from lumtracker.integrations.connectors._arr import _alt_titles, _int

    assert [_int(v) for v in (5, "7", 0, -1, "x", "1.5", float("inf"), True, None, [1])] == [
        5,
        7,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ]
    assert _alt_titles({"alternateTitles": "nope"}) == []
    assert _alt_titles({"alternateTitles": [{"title": "A"}, {"x": 1}, "s"]}) == ["A"]


def test_generated_forms_use_selects_and_numeric_fields() -> None:
    from lumtracker.integrations.connectors.radarr import RadarrConfig
    from lumtracker.integrations.connectors.sonarr import SonarrConfig
    from lumtracker.integrations.schema import describe_fields

    sonarr = {f.name: f for f in describe_fields(SonarrConfig)}
    assert sonarr["api_key"].secret and sonarr["base_url"].required
    assert sonarr["monitor"].type == "select" and "firstSeason" in (sonarr["monitor"].choices or [])
    assert sonarr["series_type"].choices == ["standard", "daily", "anime"]
    assert (
        sonarr["quality_profile_id"].type == "integer" and sonarr["quality_profile_id"].minimum == 1
    )
    assert (
        sonarr["language_profile_id"].type == "integer"
        and not sonarr["language_profile_id"].required
    )
    assert sonarr["search_on_add"].type == "boolean" and sonarr["search_on_add"].default is True
    assert sonarr["root_folder_path"].type == "string" and sonarr["tags"].type == "string"
    radarr = {f.name: f for f in describe_fields(RadarrConfig)}
    assert radarr["minimum_availability"].choices == ["announced", "inCinemas", "released"]
