"""Open Library provider tests. No network: hand-written fixtures replayed via MockTransport."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from lumtracker.models.enums import CreditRole, ImageKind, MediaType, ReleaseStatus
from lumtracker.providers import (
    MetadataProvider,
    NotFound,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)
from lumtracker.providers.client import RateLimiter, bypass_caches
from lumtracker.providers.sources.openlibrary import (
    OpenLibraryProvider,
    clean_description,
    clean_subjects,
    cover_url,
    normalize_isbn,
    parse_publish_date,
    pick_edition,
    work_id,
)
from provider_contract import ProviderContract, Sample

FIX = Path(__file__).parent / "fixtures" / "openlibrary"
DUNE = "OL893415W"
UNKNOWN = "OL404W"
WORKS = {
    DUNE: ("work_dune.json", "editions_dune.json"),
    "OL2W": ("work_minimal.json", "editions_no_pages.json"),
    "OL3W": ("work_redirect.json", "editions_empty.json"),
    "OL4W": ("work_deleted.json", "editions_empty.json"),
    "OL5W": ("work_no_author_lookup.json", "editions_empty.json"),
    "OL6W": ("work_maze.json", "editions_empty.json"),
}
AUTHORS = {"OL79034A": "author_herbert.json", "OL999A": "author_personal_only.json"}


def load(name: str) -> Any:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class Api:
    """Routes requests to fixtures and records them."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.fail_editions = False
        self.fail_authors: int | None = None

    @property
    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        params = request.url.params
        if path == "/search.json":
            q = params["q"]
            if "zzzz" in q:
                return httpx.Response(200, json=load("search_empty.json"))
            data = load("search_isbn.json" if q.startswith("isbn:") else "search_dune.json")
            data["docs"] = data["docs"][: int(params["limit"])]
            return httpx.Response(200, json=data)
        if path.startswith("/authors/"):
            if self.fail_authors:
                return httpx.Response(self.fail_authors)
            name = AUTHORS.get(path.rsplit("/", 1)[-1].removesuffix(".json"))
            if name is None:
                return httpx.Response(404, json=load("not_found.json"))
            return httpx.Response(200, json=load(name))
        if path.startswith("/works/"):
            rest = path.removeprefix("/works/")
            if rest.endswith("/editions.json"):
                key = rest.removesuffix("/editions.json")
                if self.fail_editions:
                    return httpx.Response(500, json={"error": "boom"})
                if key in WORKS:
                    return httpx.Response(200, json=load(WORKS[key][1]))
                return httpx.Response(404, json=load("not_found.json"))
            key = rest.removesuffix(".json")
            if key in WORKS:
                return httpx.Response(200, json=load(WORKS[key][0]))
        return httpx.Response(404, json=load("not_found.json"))


@pytest.fixture
def api() -> Api:
    return Api()


def make(handler: Callable[[httpx.Request], httpx.Response], **options: Any) -> OpenLibraryProvider:
    provider = OpenLibraryProvider(options or None, transport=httpx.MockTransport(handler))

    async def instant(_: float) -> None:
        return None

    provider._http._sleep = instant  # no real backoff waits
    provider._http._rate_limiter = RateLimiter(1000, 1.0)  # the real one is 1 request/second
    return provider


@pytest.fixture
def ol(api: Api) -> OpenLibraryProvider:
    return make(api)


class TestOpenLibraryContract(ProviderContract):
    samples = [Sample(MediaType.BOOK, "dune", known_id=DUNE, unknown_id=UNKNOWN)]

    @pytest.fixture
    def provider(self, api: Api) -> MetadataProvider:
        return make(api)


# -- identity ---------------------------------------------------------------------------


def test_capabilities(ol: OpenLibraryProvider) -> None:
    caps = ol.capabilities
    assert ol.name == "openlibrary"
    assert caps.media_types == {MediaType.BOOK}
    assert not caps.requires_api_key and not caps.has_units
    assert "language" in caps.options


def test_registered() -> None:
    from lumtracker.providers.registry import registered_provider_classes

    assert registered_provider_classes()["openlibrary"] is OpenLibraryProvider


async def test_requests_identify_the_client_without_personal_data(
    ol: OpenLibraryProvider, api: Api
) -> None:
    await ol.search("dune", MediaType.BOOK)
    assert api.requests[0].headers["user-agent"] == "LumTracker (self-hosted book tracker)"


async def test_manga_is_rejected(ol: OpenLibraryProvider) -> None:
    from lumtracker.providers import UnsupportedMediaType

    with pytest.raises(UnsupportedMediaType):
        await ol.search("x", MediaType.MANGA)


# -- helpers ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("0441172717", "0441172717"),
        ("0-441-17271-7", "0441172717"),
        ("080442957x", "080442957X"),
        ("978-0-441-17271-9", "9780441172719"),
        ("978 0 441 17271 9", "9780441172719"),
        ("ISBN 9780441172719", "9780441172719"),
        ("isbn:9780441172719", "9780441172719"),
        ("dune", None),
        ("12345", None),
        ("dune 1965", None),
        ("97804411727190", None),
    ],
)
def test_isbn_detection(query: str, expected: str | None) -> None:
    assert normalize_isbn(query) == expected


def test_work_id_and_cover_url() -> None:
    assert work_id("/works/OL45883W") == "OL45883W"
    assert work_id(" ol45883w ") == "OL45883W"
    for bad in ("45883", "OL1A", "../x", ""):
        with pytest.raises(NotFound):
            work_id(bad)
    assert cover_url(12345) == "https://covers.openlibrary.org/b/id/12345-L.jpg"
    assert cover_url(12345, "M") == "https://covers.openlibrary.org/b/id/12345-M.jpg"
    assert cover_url(-1) is None and cover_url(None) is None and cover_url(True) is None


def test_description_forms() -> None:
    assert clean_description("  plain  ") == "plain"
    assert clean_description({"type": "/type/text", "value": "wrapped"}) == "wrapped"
    assert clean_description("Story.\r\n\r\n----------\r\nContains: x") == "Story."
    assert clean_description({"value": 3}) is None
    assert clean_description("   ") is None and clean_description(None) is None


def test_subjects_are_cleaned_deduplicated_and_capped() -> None:
    subjects = load("work_dune.json")["subjects"]
    cleaned = clean_subjects(subjects)
    assert cleaned[:3] == ["Science fiction", "Fiction", "Ecology"]
    assert "science fiction" not in cleaned
    assert not any(":" in s or "daisy" in s.lower() or s == "In library" for s in cleaned)
    assert all(len(s) <= 40 for s in cleaned)
    assert len(cleaned) == 10
    assert clean_subjects("nope") == [] and clean_subjects([1, None]) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1965", date(1965, 1, 1)),
        ("August 1965", date(1965, 8, 1)),
        ("Aug 12, 1965", date(1965, 8, 12)),
        ("August 1, 2005", date(2005, 8, 1)),
        ("1965-08-12", date(1965, 8, 12)),
        ("1965-13-45", None),
        ("unknown", None),
        (None, None),
        (1965, None),
    ],
)
def test_publish_dates(text: Any, expected: date | None) -> None:
    assert parse_publish_date(text) == expected


def test_edition_choice_is_deterministic_and_prefers_language_then_pages() -> None:
    editions = load("editions_dune.json")["entries"]
    best = pick_edition(editions)
    assert best is not None and best["key"] == "/books/OL2222M"
    assert pick_edition(list(reversed(editions))) == best
    french = pick_edition(editions, "fre")
    assert french is not None and french["key"] == "/books/OL9999M"
    anything = pick_edition(editions, None)
    assert anything is not None and anything["key"] == "/books/OL2222M"
    assert pick_edition([]) is None


# -- search -----------------------------------------------------------------------------


async def test_search_maps_results(ol: OpenLibraryProvider, api: Api) -> None:
    results = await ol.search("dune", MediaType.BOOK)
    assert [r.external_id for r in results] == [DUNE, "OL893416W"]  # keyless/dupes dropped
    first = results[0]
    assert (first.provider, first.media_type, first.title) == (
        "openlibrary",
        MediaType.BOOK,
        "Dune",
    )
    assert first.year == 1965
    assert first.cover_url == "https://covers.openlibrary.org/b/id/12345-M.jpg"
    assert first.description == "by Frank Herbert"
    assert first.url == "https://openlibrary.org/works/OL893415W"
    second = results[1]
    assert second.cover_url is None  # missing cover
    assert second.year == 1969
    assert second.description == "by Frank Herbert, Someone Else, Third Person - Book two"
    request = api.requests[0]
    assert request.url.params["q"] == "dune"
    assert request.url.params["limit"] == "20"
    assert "cover_i" in request.url.params["fields"]


async def test_search_by_isbn_uses_the_isbn_query(ol: OpenLibraryProvider, api: Api) -> None:
    results = await ol.search("978-0-441-17271-9", MediaType.BOOK)
    assert [r.external_id for r in results] == [DUNE]
    assert api.requests[0].url.params["q"] == "isbn:9780441172719"
    await ol.search("0441172717", MediaType.BOOK)
    assert api.requests[1].url.params["q"] == "isbn:0441172717"


async def test_search_limit_blank_and_cache(ol: OpenLibraryProvider, api: Api) -> None:
    assert len(await ol.search("dune", MediaType.BOOK, limit=1)) == 1
    assert api.requests[0].url.params["limit"] == "1"
    assert await ol.search("  ", MediaType.BOOK) == []
    assert len(api.requests) == 1
    await ol.search("dune", MediaType.BOOK, limit=1)
    assert len(api.requests) == 1  # cached
    with bypass_caches():
        await ol.search("dune", MediaType.BOOK, limit=1)
    assert len(api.requests) == 2


@pytest.mark.parametrize("body", [[], {"docs": 5}, {"docs": ["not a dict"]}])
async def test_search_malformed_payload_is_provider_error(body: Any) -> None:
    ol = make(lambda r: httpx.Response(200, json=body))
    with pytest.raises(ProviderError):
        await ol.search("dune", MediaType.BOOK)


async def test_search_without_docs_key_is_empty() -> None:
    ol = make(lambda r: httpx.Response(200, json={"numFound": 0}))
    assert await ol.search("dune", MediaType.BOOK) == []


# -- details ----------------------------------------------------------------------------


async def test_details_dune(ol: OpenLibraryProvider, api: Api) -> None:
    d = await ol.get(DUNE, MediaType.BOOK)
    assert (d.provider, d.external_id, d.media_type, d.title) == (
        "openlibrary",
        DUNE,
        MediaType.BOOK,
        "Dune",
    )
    assert d.unit_count == 535  # page count of the best edition
    assert d.cross_references == {"isbn13": "9780441172719", "isbn10": "0441172717"}
    assert d.publisher == "Ace Books"
    assert d.language == "en"
    assert d.edition == "Reissue, Paperback"
    assert d.subtitle == "Dune Chronicles, Book One"
    assert d.start_date == date(1965, 1, 1)  # first publish date of the work
    assert d.release_status is ReleaseStatus.FINISHED
    assert d.description == (
        "Set on the desert planet Arrakis, Dune is the story of the boy Paul Atreides.\n\n"
        "Series: Dune Chronicles (1)"
    )
    assert d.genres[:2] == ("Science fiction", "Fiction") and len(d.genres) <= 10
    assert [t.title for t in d.titles] == ["Dune", "Dune (Ace Books)"]
    assert [(c.name, c.role) for c in d.credits] == [
        ("Frank Herbert", CreditRole.AUTHOR),
        ("Translator Person", CreditRole.AUTHOR),  # personal_name fallback
        ("Jane Doe", CreditRole.TRANSLATOR),
        ("John Roe", CreditRole.ILLUSTRATOR),
    ]
    assert [(i.kind, i.url) for i in d.images] == [
        (ImageKind.COVER, "https://covers.openlibrary.org/b/id/12345-L.jpg")
    ]
    assert d.url == "https://openlibrary.org/works/OL893415W"
    assert d.relations == ()


async def test_language_option_changes_the_edition(api: Api) -> None:
    d = await make(api, language="fre").get(DUNE, MediaType.BOOK)
    assert d.unit_count == 700
    assert d.publisher == "Pocket"
    assert d.language == "fr"
    assert d.cross_references == {"isbn13": "9782266233200"}


async def test_editions_without_pages_leave_unit_count_empty(ol: OpenLibraryProvider) -> None:
    d = await ol.get("OL2W", MediaType.BOOK)
    assert d.unit_count is None
    assert d.images == ()  # only a -1 cover id
    assert d.genres == ()
    assert d.description == "Plain text."
    assert d.cross_references == {"isbn13": "9780000000002"}
    assert d.start_date is None
    assert d.credits == ()


async def test_work_without_editions_still_has_details(ol: OpenLibraryProvider) -> None:
    d = await ol.get("OL6W", MediaType.BOOK)
    assert d.title == "The Maze"
    assert d.unit_count is None and d.cross_references == {} and d.publisher is None
    assert d.start_date == date(1987, 3, 1)
    assert d.images[0].url.endswith("/42-L.jpg")


async def test_failing_editions_are_tolerated(ol: OpenLibraryProvider, api: Api) -> None:
    api.fail_editions = True
    d = await ol.get(DUNE, MediaType.BOOK)
    assert d.title == "Dune" and d.unit_count is None and d.cross_references == {}


@pytest.mark.parametrize("status", [404, 500])
async def test_author_lookup_failure_is_tolerated(
    ol: OpenLibraryProvider, api: Api, status: int
) -> None:
    api.fail_authors = status
    d = await ol.get(DUNE, MediaType.BOOK)
    assert d.unit_count == 535
    assert [c.role for c in d.credits] == [CreditRole.TRANSLATOR, CreditRole.ILLUSTRATOR]
    orphan = await ol.get("OL5W", MediaType.BOOK)
    assert orphan.credits == ()


async def test_author_lookups_are_cached(ol: OpenLibraryProvider, api: Api) -> None:
    await ol.get(DUNE, MediaType.BOOK)
    before = len(api.requests)
    await ol.get(DUNE, MediaType.BOOK)
    assert len(api.requests) == before


async def test_redirected_work_follows_to_the_survivor(ol: OpenLibraryProvider, api: Api) -> None:
    d = await ol.get("OL3W", MediaType.BOOK)
    assert d.external_id == "OL3W"  # the id asked for is kept
    assert d.title == "Dune"
    assert "/works/OL893415W.json" in api.paths


async def test_deleted_and_unknown_works_are_not_found(ol: OpenLibraryProvider) -> None:
    with pytest.raises(NotFound):
        await ol.get("OL4W", MediaType.BOOK)
    with pytest.raises(NotFound):
        await ol.get(UNKNOWN, MediaType.BOOK)
    with pytest.raises(NotFound):
        await ol.get("not-an-id", MediaType.BOOK)


@pytest.mark.parametrize("body", [[], {"key": "/works/OL1W"}, {"title": "x", "covers": [True, 5]}])
async def test_details_odd_payloads(body: Any) -> None:
    ol = make(lambda r: httpx.Response(200, json=body if "editions" not in r.url.path else {}))
    if isinstance(body, dict) and body.get("title"):
        assert (await ol.get("OL1W", MediaType.BOOK)).images[0].url.endswith("/5-L.jpg")
    else:
        with pytest.raises(ProviderError):
            await ol.get("OL1W", MediaType.BOOK)


# -- shared client behaviour (retry, rate limit, 5xx) ------------------------------------


async def test_server_errors_are_retried_then_unavailable() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(503)

    ol = make(handler, retries=2)
    with pytest.raises(ProviderUnavailable):
        await ol.search("dune", MediaType.BOOK)
    assert len(calls) == 3


async def test_transient_failure_recovers(api: Api) -> None:
    state = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["n"] += 1
        return httpx.Response(502) if state["n"] == 1 else api(request)

    results = await make(handler).search("dune", MediaType.BOOK)
    assert results and state["n"] == 2


async def test_rate_limit_exhaustion_is_rate_limited() -> None:
    ol = make(lambda r: httpx.Response(429, headers={"Retry-After": "1"}), retries=1)
    with pytest.raises(RateLimited):
        await ol.search("dune", MediaType.BOOK)


def test_rate_limit_is_one_per_second() -> None:
    ol = OpenLibraryProvider(None, transport=httpx.MockTransport(Api()))
    limiter = ol._http._rate_limiter
    assert limiter is not None and (limiter.max_calls, limiter.period) == (1, 1.0)
    assert ol._http._cache is not None and ol._http._cache.ttl == 24 * 3600


def test_option_values_are_clamped(api: Api) -> None:
    p = make(api, timeout_seconds=9999, retries="x", deadline_seconds=True, language="  ")
    assert (p._http._timeout, p._http._retries, p._http._deadline) == (120.0, 2, 25.0)
    assert p._language == "eng"
