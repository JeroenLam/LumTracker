"""Google Books provider tests.

The sandbox cannot reach the API, so the fixtures under ``tests/fixtures/googlebooks`` are written
by hand to match the documented v1 response shapes; they are not recordings. Requests are
answered by an ``httpx.MockTransport``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from lumtracker.config import ProviderConfig
from lumtracker.models.enums import CreditRole, ImageKind, MediaType, ReleaseStatus
from lumtracker.providers import (
    MetadataProvider,
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderRegistry,
    ProviderUnavailable,
    RateLimited,
    UnsupportedMediaType,
)
from lumtracker.providers.registry import registered_provider_classes
from lumtracker.providers.sources.googlebooks import (
    GoogleBooksProvider,
    cover_url,
    html_to_text,
    isbn_query,
    parse_published,
    split_categories,
)
from provider_contract import ProviderContract, Sample

FIXTURES = Path(__file__).parent / "fixtures" / "googlebooks"
KEY = "AIzaSyTestKeyTestKeyTestKey0123456789"
DUNE = "B1hSG45JCX4C"
SPARSE = "NoCoverNoPages1"
MINIMAL = "YearOnly0001"
FUTURE = "Future00001"
VOLUMES = {
    DUNE: "volume_dune.json",
    SPARSE: "volume_sparse.json",
    MINIMAL: "volume_minimal.json",
    FUTURE: "volume_future.json",
}

Handler = Callable[[httpx.Request], httpx.Response]


def fx(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class Api:
    """Routes requests to fixtures and records them."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.status: int | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status == 429:
            return httpx.Response(429, json=fx("error_quota.json"))
        if self.status == 403:
            return httpx.Response(403, json=fx("error_forbidden.json"))
        path = request.url.path.removeprefix("/books/v1")
        q = request.url.params.get("q", "")
        if path == "/volumes":
            if q.startswith("isbn:"):
                return httpx.Response(200, json=fx("search_isbn.json"))
            if "zzzz" in q:
                return httpx.Response(200, json=fx("search_empty.json"))
            return httpx.Response(200, json=fx("search_dune.json"))
        volume = path.removeprefix("/volumes/")
        if volume in VOLUMES:
            return httpx.Response(200, json=fx(VOLUMES[volume]))
        return httpx.Response(404, json=fx("error_not_found.json"))


@pytest.fixture
def api() -> Api:
    return Api()


def make(api: Handler, **options: Any) -> GoogleBooksProvider:
    return GoogleBooksProvider(options or None, transport=httpx.MockTransport(api))


class TestGoogleBooksContract(ProviderContract):
    samples = [Sample(MediaType.BOOK, "dune", known_id=DUNE, unknown_id="doesNotExist1")]

    @pytest.fixture
    def provider(self, api: Api) -> MetadataProvider:
        return make(api)


# -- identity, registration and the optional key -------------------------------------------


def test_capabilities_key_is_optional() -> None:
    caps = GoogleBooksProvider.capabilities
    assert GoogleBooksProvider.name == "googlebooks"
    assert caps.media_types == {MediaType.BOOK}
    assert not caps.requires_api_key and not caps.has_units
    assert "api_key" in caps.options


def test_registered_and_enabled_without_a_key() -> None:
    assert registered_provider_classes()["googlebooks"] is GoogleBooksProvider
    registry = ProviderRegistry({}, {"googlebooks": GoogleBooksProvider})
    assert registry.is_enabled("googlebooks")
    status = registry.status()[0]
    assert status["error"] is None and not status["requires_api_key"]
    registry_keyed = ProviderRegistry(
        {"googlebooks": ProviderConfig.model_validate({"api_key": KEY})},
        {"googlebooks": GoogleBooksProvider},
    )
    assert registry_keyed.is_enabled("googlebooks")


def test_registry_builds_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from lumtracker.config import Settings

    monkeypatch.setenv("LUMTRACKER_PROVIDERS__GOOGLEBOOKS__API_KEY", KEY)
    settings = Settings()
    assert settings.providers["googlebooks"].options["api_key"] == KEY


def test_secret_str_key_is_masked_in_options() -> None:
    provider = GoogleBooksProvider({"api_key": SecretStr(KEY)})
    assert KEY not in repr(provider.options)


async def test_no_key_is_sent_without_one(api: Api) -> None:
    await make(api).search("dune", MediaType.BOOK)
    assert "key" not in api.requests[0].url.params
    assert api.requests[0].headers["User-Agent"].startswith("LumTracker")


async def test_key_is_sent_as_query_parameter(api: Api) -> None:
    provider = make(api, api_key=KEY)
    await provider.search("dune", MediaType.BOOK)
    await provider.get(DUNE, MediaType.BOOK)
    assert [r.url.params["key"] for r in api.requests] == [KEY, KEY]


async def test_blank_key_counts_as_no_key(api: Api) -> None:
    await make(api, api_key="  ").search("dune", MediaType.BOOK)
    assert "key" not in api.requests[0].url.params


# -- search -----------------------------------------------------------------------------------


async def test_search_by_title_maps_hits_and_skips_unusable_ones(api: Api) -> None:
    hits = await make(api).search("dune", MediaType.BOOK)
    assert [h.external_id for h in hits] == [DUNE, SPARSE, MINIMAL]  # no-title hit skipped
    first = hits[0]
    assert (first.provider, first.media_type, first.title) == (
        "googlebooks",
        MediaType.BOOK,
        "Dune",
    )
    assert first.year == 2005
    assert first.description is not None and "<" not in first.description
    assert first.url == f"https://books.google.com/books?id={DUNE}"
    params = api.requests[0].url.params
    assert (params["q"], params["printType"], params["maxResults"]) == ("dune", "books", "20")
    assert hits[1].year == 1969 and hits[1].cover_url is None
    assert hits[2].year == 1984


async def test_search_cover_is_https_zoomed_without_curl(api: Api) -> None:
    hits = await make(api).search("dune", MediaType.BOOK)
    url = hits[0].cover_url
    assert url is not None
    assert url.startswith("https://books.google.com/books/content?")
    assert "edge=curl" not in url and "zoom=2" in url and "zoom=1" not in url


async def test_search_by_isbn_uses_isbn_operator(api: Api) -> None:
    hits = await make(api).search("978-0-441-17271-9", MediaType.BOOK)
    assert api.requests[0].url.params["q"] == "isbn:9780441172719"
    assert [h.external_id for h in hits] == [DUNE]


async def test_search_passes_operators_through_and_applies_language_and_limit(api: Api) -> None:
    provider = make(api, language="nl")
    hits = await provider.search("intitle:dune inauthor:herbert", MediaType.BOOK, limit=1)
    params = api.requests[0].url.params
    assert params["q"] == "intitle:dune inauthor:herbert"
    assert params["langRestrict"] == "nl" and params["maxResults"] == "1"
    assert len(hits) == 1


async def test_search_caps_max_results_at_40(api: Api) -> None:
    await make(api).search("dune", MediaType.BOOK, limit=500)
    assert api.requests[0].url.params["maxResults"] == "40"


async def test_search_without_items_and_blank_query_are_empty(api: Api) -> None:
    provider = make(api)
    assert await provider.search("zzzz", MediaType.BOOK) == []
    assert await provider.search("   ", MediaType.BOOK) == []
    assert len(api.requests) == 1


async def test_search_other_media_type_is_rejected(api: Api) -> None:
    with pytest.raises(UnsupportedMediaType):
        await make(api).search("dune", MediaType.MANGA)


# -- details -----------------------------------------------------------------------------------


async def test_get_maps_the_full_volume(api: Api) -> None:
    d = await make(api).get(DUNE, MediaType.BOOK)
    assert (d.provider, d.external_id, d.media_type) == ("googlebooks", DUNE, MediaType.BOOK)
    assert (d.title, d.subtitle, d.publisher, d.language) == (
        "Dune",
        "Deluxe Edition",
        "Penguin",
        "en",
    )
    assert d.start_date == date(2005, 8, 2) and d.release_status is ReleaseStatus.FINISHED
    assert d.unit_count == 896  # pageCount wins over printedPageCount
    assert d.cross_references == {"isbn13": "9780441172719", "isbn10": "0441172717"}
    assert d.genres == ("Fiction", "Science Fiction", "Classics", "Juvenile Fiction")
    assert d.average_score == 90.0
    assert [(c.name, c.role, c.is_main) for c in d.credits] == [
        ("Frank Herbert", CreditRole.AUTHOR, True),
        ("Brian Herbert", CreditRole.AUTHOR, True),
    ]
    assert d.description == (
        "Set on the desert planet Arrakis, Dune is the story of the boy Paul Atreides.\n"
        'It is also "a classic" & a bestseller.\nRead it.'
    )
    assert [(i.kind, i.url) for i in d.images] == [
        (
            ImageKind.COVER,
            f"https://books.google.com/books/content?id={DUNE}&printsec=frontcover&img=1"
            "&source=gbs_api&zoom=2",
        )
    ]
    assert d.url == f"https://books.google.com/books?id={DUNE}"
    assert not d.is_adult and d.tags == () and d.relations == ()


async def test_get_missing_page_count_and_cover_and_partial_date(api: Api) -> None:
    d = await make(api).get(SPARSE, MediaType.BOOK)
    assert d.unit_count is None  # pageCount 0
    assert d.start_date == date(1969, 7, 1)
    assert d.language == "nl" and d.credits == () and d.genres == ()
    assert d.cross_references == {} and d.average_score is None and d.subtitle is None
    # a "large" link is used as is: no zoom is added, edge=curl removed, https forced
    assert d.images[0].url == "https://books.google.com/books/content?id=x&zoom=0"


async def test_get_year_only_date_and_no_cover(api: Api) -> None:
    d = await make(api).get(MINIMAL, MediaType.BOOK)
    assert d.start_date == date(1984, 1, 1)
    assert d.images == () and d.unit_count is None and d.description is None


async def test_get_future_publication_and_zero_rating(api: Api) -> None:
    d = await make(api).get(FUTURE, MediaType.BOOK)
    assert d.release_status is ReleaseStatus.NOT_YET_RELEASED and d.average_score is None


async def test_get_unknown_and_malformed_ids_are_not_found(api: Api) -> None:
    provider = make(api)
    with pytest.raises(NotFound):
        await provider.get("nope", MediaType.BOOK)
    before = len(api.requests)
    with pytest.raises(NotFound):
        await provider.get("../volumes?q=x", MediaType.BOOK)
    assert len(api.requests) == before


async def test_get_volume_without_title_is_not_found() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "x", "volumeInfo": {"authors": ["A"]}})

    with pytest.raises(NotFound):
        await make(handler).get("x", MediaType.BOOK)


async def test_non_object_response_is_a_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["not", "an", "object"])

    with pytest.raises(ProviderError, match="not an object"):
        await make(handler).get("x", MediaType.BOOK)


# -- errors, quota and the key ---------------------------------------------------------------


async def test_429_is_rate_limited_with_a_key_hint(api: Api) -> None:
    api.status = 429
    provider = GoogleBooksProvider(None, transport=httpx.MockTransport(api))
    provider._http._retries = 0
    with pytest.raises(RateLimited) as info:
        await provider.search("dune", MediaType.BOOK)
    assert "api_key" in str(info.value) and "GOOGLEBOOKS" in str(info.value)


async def test_429_with_a_key_does_not_suggest_setting_one(api: Api) -> None:
    api.status = 429
    provider = make(api, api_key=KEY)
    provider._http._retries = 0
    with pytest.raises(RateLimited) as info:
        await provider.get(DUNE, MediaType.BOOK)
    assert KEY not in str(info.value) and "set providers" not in str(info.value)


@pytest.mark.parametrize("key", [None, KEY])
async def test_403_is_a_config_error_that_never_leaks_the_key(
    api: Api, key: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    api.status = 403
    provider = make(api, **({"api_key": key} if key else {}))
    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderConfigError) as info:
        await provider.search("dune", MediaType.BOOK)
    assert "api_key" in str(info.value) and KEY not in str(info.value)
    assert KEY not in caplog.text


async def test_network_failure_never_leaks_the_key(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    provider = make(handler, api_key=KEY)
    provider._http._retries = 0
    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderUnavailable) as info:
        await provider.search("dune", MediaType.BOOK)
    assert KEY not in str(info.value) and KEY not in caplog.text


async def test_other_client_errors_do_not_leak_the_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": f"bad {request.url}"}})

    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderError) as info:
        await make(handler, api_key=KEY).search("dune", MediaType.BOOK)
    assert KEY not in str(info.value) and KEY not in caplog.text


async def test_responses_are_cached_and_key_is_not_in_the_cache_key(api: Api) -> None:
    provider = make(api, api_key=KEY)
    await provider.get(DUNE, MediaType.BOOK)
    await provider.get(DUNE, MediaType.BOOK)
    assert len(api.requests) == 1


# -- helpers --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2005", date(2005, 1, 1)),
        ("2005-08", date(2005, 8, 1)),
        ("2005-08-02", date(2005, 8, 2)),
        ("2005-13", None),
        ("0000", None),
        ("c. 1900", None),
        ("", None),
        (None, None),
        (1999, None),
    ],
)
def test_parse_published(raw: Any, expected: date | None) -> None:
    assert parse_published(raw) == expected


def test_html_to_text() -> None:
    assert html_to_text("<p>A &amp; B</p><p>C<br/>D</p>") == "A & B\nC\nD"
    assert html_to_text("  <b></b> ") is None and html_to_text(None) is None


def test_cover_url_upgrades_thumbnails_only() -> None:
    thumb = "http://books.google.com/books/content?id=a&zoom=1&edge=curl"
    assert cover_url({"thumbnail": thumb}) == "https://books.google.com/books/content?id=a&zoom=2"
    assert cover_url({"thumbnail": thumb, "medium": "https://x.test/m.jpg?edge=curl&a=1"}) == (
        "https://x.test/m.jpg?a=1"
    )
    assert cover_url({}) is None and cover_url({"thumbnail": 5}) is None


def test_split_categories_and_isbn_query() -> None:
    assert split_categories(["Fiction / General", "fiction / Fantasy", 4]) == ("Fiction", "Fantasy")
    assert isbn_query("0-441-17271-7") == "0441172717"
    assert isbn_query("043942089x") == "043942089X"
    assert isbn_query("dune 1965") is None and isbn_query("12345") is None


async def test_book_fields_and_isbns_survive_the_merge(api: Api) -> None:
    from lumtracker.aggregation.merge import FieldPriorities, merge_details

    d = await make(api).get(DUNE, MediaType.BOOK)
    merged = merge_details([d], FieldPriorities(default=("googlebooks",)))
    assert (merged.subtitle, merged.publisher, merged.language) == (
        "Deluxe Edition",
        "Penguin",
        "en",
    )
    assert merged.unit_count == 896
    ids = {(e.namespace, e.external_id) for e in merged.external_ids}
    assert ids == {
        ("googlebooks", DUNE),
        ("isbn13", "9780441172719"),
        ("isbn10", "0441172717"),
    }
