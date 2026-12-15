"""Books in the aggregation layer: one ``Media`` per work from Open Library and Google Books (#74).

Scripted providers stand in for the two book sources (no network). The last section drives the
real providers through the HTTP API with hand-written responses, with every non-book source
switched off, as the other provider tests do.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from conftest import PASSWORD
from lumtracker.aggregation.images import ImageCache, ImageFetchError
from lumtracker.aggregation.matching import (
    authors_compatible,
    group_search_results,
    isbn13_of,
    normalize_isbn,
    prepare_book_hits,
    same_book,
)
from lumtracker.aggregation.merge import BOOK_FIELD_PRIORITY
from lumtracker.aggregation.policy import RefreshKind, RefreshPolicy
from lumtracker.aggregation.service import AggregationService
from lumtracker.config import AggregationSettings, Settings
from lumtracker.db import create_engine, create_session_factory, run_migrations
from lumtracker.main import create_app
from lumtracker.models import Media
from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaType,
    ReleaseStatus,
    TitleKind,
)
from lumtracker.providers import (
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderCapabilities,
    ProviderRegistry,
    ProviderUnavailable,
    SearchResult,
    UnitInfo,
)
from lumtracker.providers.client import _BYPASS_CACHE, RateLimiter
from lumtracker.providers.dto import CreditDTO, ImageDTO, TitleDTO
from lumtracker.providers.sources.googlebooks import GoogleBooksProvider
from lumtracker.providers.sources.openlibrary import OpenLibraryProvider
from lumtracker.refresh.service import refresh_item
from lumtracker.search.service import SearchService

T0 = datetime(2026, 1, 1, 12, tzinfo=UTC)

DUNE_OL = "OL893415W"
DUNE_MESSIAH_OL = "OL893416W"
DUNE_GB = "B1hSG45JCX4C"
DUNE_MESSIAH_GB = "MsgGB0000001"
ISBN_DUNE = "9780441172719"
ISBN10_DUNE = "0441172717"
ISBN_MESSIAH = "9780441172726"

#: A 1x1 transparent GIF, what Open Library serves for a cover it does not have.
GIF_1X1 = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00"
    b",\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
)
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


# --- scripted world ---------------------------------------------------------------------


@dataclass
class BookWorld:
    """What the two fake book providers know, plus knobs to break them and a call log."""

    details: dict[tuple[str, str], MediaDetails] = field(default_factory=dict)
    #: ``(provider, query)`` -> hits; ``(provider, "*")`` answers any other query.
    hits: dict[tuple[str, str], list[SearchResult]] = field(default_factory=dict)
    broken: set[tuple[str, str]] = field(default_factory=set)  # (provider, method)
    calls: dict[tuple[str, str], int] = field(default_factory=dict)
    #: Whether each ``get`` ran inside ``bypass_caches`` (a forced refresh).
    bypassed: list[bool] = field(default_factory=list)

    def count(self, provider: str, method: str) -> int:
        return self.calls.get((provider, method), 0)


class BookFake(MetadataProvider):
    """A scripted book source; subclasses set the name."""

    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.BOOK})
    )

    def __init__(self, options: Mapping[str, Any] | None = None, *, world: BookWorld) -> None:
        super().__init__(options)
        self.world = world

    def _enter(self, method: str) -> None:
        key = (self.name, method)
        self.world.calls[key] = self.world.calls.get(key, 0) + 1
        if key in self.world.broken:
            raise ProviderUnavailable("boom", provider=self.name)

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        self._enter("search")
        hits = self.world.hits.get((self.name, query), self.world.hits.get((self.name, "*"), []))
        return list(hits)[:limit]

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.require_support(media_type)
        self._enter("get")
        self.world.bypassed.append(bool(_BYPASS_CACHE.get()))
        try:
            return self.world.details[(self.name, external_id)]
        except KeyError:
            raise NotFound(external_id, provider=self.name) from None

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        return []


class OpenLibraryFake(BookFake):
    name: ClassVar[str] = "openlibrary"
    display_name: ClassVar[str] = "Open Library"


class GoogleBooksFake(BookFake):
    name: ClassVar[str] = "googlebooks"
    display_name: ClassVar[str] = "Google Books"


CLASSES: dict[str, type[MetadataProvider]] = {
    "openlibrary": OpenLibraryFake,
    "googlebooks": GoogleBooksFake,
}


def authors(*names: str) -> tuple[CreditDTO, ...]:
    return tuple(
        CreditDTO(name=n, kind=CreatorKind.PERSON, role=CreditRole.AUTHOR, is_main=i == 0)
        for i, n in enumerate(names)
    )


def ol_dune(**kw: Any) -> MediaDetails:
    """Open Library's view of Dune: first publication date, the work's description, an edition
    with 412 pages and the paperback ISBNs."""
    base: dict[str, Any] = {
        "provider": "openlibrary",
        "external_id": DUNE_OL,
        "media_type": MediaType.BOOK,
        "title": "Dune",
        "release_status": ReleaseStatus.FINISHED,
        "titles": (TitleDTO(kind=TitleKind.ENGLISH, title="Dune"),),
        "description": "The desert planet saga (Open Library).",
        "start_date": date(1965, 1, 1),
        "unit_count": 412,
        "publisher": "Ace",
        "language": "en",
        "edition": "Paperback",
        "genres": ("Science fiction",),
        "credits": authors("Frank Herbert"),
        "images": (ImageDTO(kind=ImageKind.COVER, url="https://covers.example/ol-12345-L.jpg"),),
        "cross_references": {"isbn13": ISBN_DUNE, "isbn10": ISBN10_DUNE},
        "url": f"https://openlibrary.org/works/{DUNE_OL}",
    }
    return MediaDetails(**{**base, **kw})


def gb_dune(**kw: Any) -> MediaDetails:
    """Google Books' view of the same book: its own description, page count and publisher."""
    base: dict[str, Any] = {
        "provider": "googlebooks",
        "external_id": DUNE_GB,
        "media_type": MediaType.BOOK,
        "title": "Dune",
        "release_status": ReleaseStatus.FINISHED,
        "titles": (TitleDTO(kind=TitleKind.ENGLISH, title="Dune"),),
        "description": "A stark desert epic (Google Books).",
        "start_date": date(1987, 4, 1),
        "unit_count": 896,
        "publisher": "Ace Books",
        "language": "en",
        "genres": ("Fiction",),
        "credits": authors("Frank Herbert"),
        "images": (ImageDTO(kind=ImageKind.COVER, url="https://books.example/gb-dune.png"),),
        "cross_references": {"isbn13": ISBN_DUNE, "isbn10": ISBN10_DUNE},
        "url": f"https://books.google.com/books?id={DUNE_GB}",
    }
    return MediaDetails(**{**base, **kw})


def ol_hit(ref: str, title: str, *, isbns: tuple[str, ...] = (), **kw: Any) -> SearchResult:
    base: dict[str, Any] = {
        "provider": "openlibrary",
        "external_id": ref,
        "media_type": MediaType.BOOK,
        "title": title,
        "year": 1965,
        "authors": ("Frank Herbert",),
        "isbns": isbns,
    }
    return SearchResult(**{**base, **kw})


def gb_hit(ref: str, title: str, *, isbns: tuple[str, ...] = (), **kw: Any) -> SearchResult:
    base: dict[str, Any] = {
        "provider": "googlebooks",
        "external_id": ref,
        "media_type": MediaType.BOOK,
        "title": title,
        "year": 1987,
        "authors": ("Frank Herbert",),
        "isbns": isbns,
    }
    return SearchResult(**{**base, **kw})


def dune_world() -> BookWorld:
    """Both sources know Dune; each answers any title search with its own Dune."""
    w = BookWorld()
    w.details[("openlibrary", DUNE_OL)] = ol_dune()
    w.details[("googlebooks", DUNE_GB)] = gb_dune()
    w.hits[("openlibrary", "*")] = [ol_hit(DUNE_OL, "Dune", isbns=(ISBN_DUNE, ISBN10_DUNE))]
    w.hits[("googlebooks", "*")] = [gb_hit(DUNE_GB, "Dune", isbns=(ISBN_DUNE, ISBN10_DUNE))]
    return w


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


def make_service(
    world: BookWorld,
    clock: Clock | None = None,
    *,
    settings: AggregationSettings | None = None,
    images: ImageCache | None = None,
) -> AggregationService:
    registry = ProviderRegistry(
        {},
        CLASSES,
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )
    return AggregationService(
        registry, settings or AggregationSettings(), images=images, clock=clock or Clock()
    )


@pytest.fixture
async def session(tmp_path: Path) -> AsyncIterator[AsyncSession]:
    url = f"sqlite+aiosqlite:///{tmp_path / 'books.db'}"
    await run_migrations(url)
    engine = create_engine(url)
    try:
        async with create_session_factory(engine)() as s:
            yield s
    finally:
        await engine.dispose()


@pytest.fixture
def world() -> BookWorld:
    return dune_world()


async def media_count(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(Media)) or 0)


def ids_of(media: Media) -> set[tuple[str, str]]:
    return {(e.provider, e.external_id) for e in media.external_ids}


# --- pure matching ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0-441-17271-7", "0441172717"),
        ("978-0-441-17271-9", "9780441172719"),
        ("ISBN 0441172717", "0441172717"),
        ("12345", None),
    ],
)
def test_normalize_isbn(raw: str, expected: str | None) -> None:
    assert normalize_isbn(raw) == expected


def test_isbn10_and_isbn13_of_one_edition_are_the_same_book() -> None:
    assert isbn13_of(ISBN10_DUNE) == ISBN_DUNE
    assert isbn13_of(ISBN_DUNE) == ISBN_DUNE
    assert isbn13_of("9780441172718") is None  # bad check digit


def test_authors_match_across_name_orders_and_reject_other_authors() -> None:
    assert authors_compatible(["Herbert, Frank"], ["Frank Herbert"])
    assert authors_compatible([], ["Anyone"])
    assert not authors_compatible(["Frank Herbert"], ["Someone Else"])


def test_same_book_by_isbn_or_by_title_and_author_but_not_sequels() -> None:
    assert same_book(["Dune"], [], [ISBN10_DUNE], ["Dune Restored"], [], [ISBN_DUNE])
    assert same_book(["Dune"], ["Frank Herbert"], [], ["Dune"], ["Herbert, Frank"], [])
    assert not same_book(["Dune"], ["Frank Herbert"], [], ["Dune Messiah"], ["Frank Herbert"], [])
    assert not same_book(["Dune"], ["Frank Herbert"], [], ["Dune"], ["Someone Else"], [])


def test_search_groups_one_book_across_providers_and_keeps_volumes_apart() -> None:
    hits = [
        ol_hit(DUNE_OL, "Dune", isbns=(ISBN10_DUNE,)),
        ol_hit(DUNE_MESSIAH_OL, "Dune Messiah"),
        gb_hit(DUNE_GB, "Dune", isbns=(ISBN_DUNE,)),
        gb_hit(DUNE_MESSIAH_GB, "Dune Messiah"),
    ]
    groups = group_search_results(hits, threshold=0.9)
    assert [[h.external_id for h in g] for g in groups] == [
        [DUNE_OL, DUNE_GB],
        [DUNE_MESSIAH_OL, DUNE_MESSIAH_GB],
    ]


def test_an_isbn_query_keeps_one_book_hit_per_provider() -> None:
    hits = [gb_hit(DUNE_GB, "Dune"), gb_hit("OTHER", "Dune (duplicate row)")]
    kept = prepare_book_hits("978-0-441-17271-9", hits)
    assert [h.external_id for h in kept] == [DUNE_GB]
    assert ISBN_DUNE in kept[0].isbns  # the queried ISBN is attached to the hit


# --- materialize: two providers, one work ------------------------------------------------


async def test_two_providers_become_one_work_with_both_ids(
    session: AsyncSession, world: BookWorld
) -> None:
    svc = make_service(world)
    first = await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)
    second = await svc.materialize(session, "googlebooks", DUNE_GB, MediaType.BOOK)

    assert first.created and not second.created
    media = second.media
    assert media.id == first.media.id
    assert await media_count(session) == 1
    assert ids_of(media) == {
        ("openlibrary", DUNE_OL),
        ("googlebooks", DUNE_GB),
        ("isbn13", ISBN_DUNE),
        ("isbn10", ISBN10_DUNE),
    }
    assert all(e.media_type is MediaType.BOOK for e in media.external_ids)


async def test_field_priority_follows_the_documented_table(
    session: AsyncSession, world: BookWorld
) -> None:
    svc = make_service(world)
    await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)
    media = (await svc.materialize(session, "googlebooks", DUNE_GB, MediaType.BOOK)).media

    # Google Books: description, page count, publisher, language.
    assert media.description == "A stark desert epic (Google Books)."
    assert media.unit_count == 896
    assert media.publisher == "Ace Books"
    # Open Library: first publication date, authors; its cover is listed first (no caching here).
    assert media.start_date == date(1965, 1, 1)
    assert [c.creator.name for c in media.credits] == ["Frank Herbert"]
    assert [i.url for i in media.images] == [
        "https://covers.example/ol-12345-L.jpg",
        "https://books.example/gb-dune.png",
    ]


def test_book_priority_table_is_the_documented_one() -> None:
    assert BOOK_FIELD_PRIORITY["title"] == ("openlibrary", "googlebooks")
    assert BOOK_FIELD_PRIORITY["dates"] == ("openlibrary", "googlebooks")
    assert BOOK_FIELD_PRIORITY["description"] == ("googlebooks", "openlibrary")
    assert BOOK_FIELD_PRIORITY["counts"] == ("googlebooks", "openlibrary")
    assert BOOK_FIELD_PRIORITY["edition"] == ("googlebooks", "openlibrary")


async def test_isbn_in_the_database_merges_either_way_round(
    session: AsyncSession, world: BookWorld
) -> None:
    """Both providers' search is down, so only the ISBN can join the two records."""
    world.broken |= {("openlibrary", "search"), ("googlebooks", "search")}
    svc = make_service(world)
    gb = await svc.materialize(session, "googlebooks", DUNE_GB, MediaType.BOOK)
    ol = await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)
    assert ol.media.id == gb.media.id
    assert await media_count(session) == 1


@pytest.mark.parametrize(
    ("down", "added"),
    [("googlebooks", "openlibrary"), ("openlibrary", "googlebooks")],
)
async def test_adding_through_either_source_works_while_the_other_is_down(
    session: AsyncSession, world: BookWorld, down: str, added: str
) -> None:
    """The reference that was added answers; the other source only costs a warning."""
    world.broken.add((down, "get"))
    world.broken.add((down, "search"))
    svc = make_service(world)
    ref = DUNE_OL if added == "openlibrary" else DUNE_GB
    result = await svc.materialize(session, added, ref, MediaType.BOOK)
    assert ids_of(result.media) >= {(added, ref), ("isbn13", ISBN_DUNE)}
    assert all(p != down for p, _ in ids_of(result.media))
    assert result.warnings  # the other source was asked and failed


async def test_adding_the_same_book_twice_is_one_media_and_no_refetch(
    session: AsyncSession, world: BookWorld
) -> None:
    svc = make_service(world)
    first = await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)
    again = await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)
    assert again.media.id == first.media.id and not again.created
    assert world.count("openlibrary", "get") == 1  # fresh, served from the stored row
    await svc.materialize(session, "googlebooks", DUNE_GB, MediaType.BOOK)
    assert await media_count(session) == 1


async def test_different_volumes_stay_separate_media(
    session: AsyncSession, world: BookWorld
) -> None:
    world.details[("openlibrary", DUNE_MESSIAH_OL)] = ol_dune(
        external_id=DUNE_MESSIAH_OL,
        title="Dune Messiah",
        titles=(TitleDTO(kind=TitleKind.ENGLISH, title="Dune Messiah"),),
        description="The sequel.",
        cross_references={"isbn13": ISBN_MESSIAH},
        start_date=date(1969, 1, 1),
    )
    world.details[("googlebooks", DUNE_MESSIAH_GB)] = gb_dune(
        external_id=DUNE_MESSIAH_GB,
        title="Dune Messiah",
        titles=(TitleDTO(kind=TitleKind.ENGLISH, title="Dune Messiah"),),
        description="The sequel (GB).",
        cross_references={"isbn13": ISBN_MESSIAH},
    )
    # Searching by the sequel's title: the first Dune must not be taken for it.
    world.hits[("openlibrary", "Dune Messiah")] = [
        ol_hit(DUNE_OL, "Dune"),
        ol_hit(DUNE_MESSIAH_OL, "Dune Messiah", year=1969),
    ]
    svc = make_service(world)
    dune = await svc.materialize(session, "googlebooks", DUNE_GB, MediaType.BOOK)
    messiah = await svc.materialize(session, "googlebooks", DUNE_MESSIAH_GB, MediaType.BOOK)
    assert messiah.media.id != dune.media.id
    assert await media_count(session) == 2
    assert ("openlibrary", DUNE_OL) not in ids_of(messiah.media)
    assert messiah.media.title == "Dune Messiah"


# --- missing page counts and edition ISBNs -----------------------------------------------


async def test_missing_page_count_falls_back_to_open_library(
    session: AsyncSession, world: BookWorld
) -> None:
    world.details[("googlebooks", DUNE_GB)] = gb_dune(unit_count=None)
    svc = make_service(world)
    await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)
    media = (await svc.materialize(session, "googlebooks", DUNE_GB, MediaType.BOOK)).media
    assert media.unit_count == 412


async def test_no_page_count_anywhere_stays_none(session: AsyncSession, world: BookWorld) -> None:
    world.details[("openlibrary", DUNE_OL)] = ol_dune(unit_count=None)
    world.details[("googlebooks", DUNE_GB)] = gb_dune(unit_count=None)
    svc = make_service(world)
    media = (await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)).media
    assert media.unit_count is None


async def test_isbns_come_from_the_edition_that_gave_the_page_count(
    session: AsyncSession, world: BookWorld
) -> None:
    # Open Library's edition is another printing (other ISBN, 412 pages); Google Books' volume
    # has the page count, so its ISBN is stored. Google Books joins later (its search is down
    # at first), so the stored Open Library ISBN has to be replaced when it arrives.
    world.details[("openlibrary", DUNE_OL)] = ol_dune(
        cross_references={"isbn13": ISBN_MESSIAH, "isbn10": "0000000000"}
    )
    world.details[("googlebooks", DUNE_GB)] = gb_dune(cross_references={"isbn13": ISBN_DUNE})
    world.broken.add(("googlebooks", "search"))
    svc = make_service(world)
    first = (await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)).media
    assert ("isbn13", ISBN_MESSIAH) in ids_of(first)

    world.broken.discard(("googlebooks", "search"))
    media = (await svc.materialize(session, "googlebooks", DUNE_GB, MediaType.BOOK)).media
    assert media.id == first.id
    isbns = {e.provider: e.external_id for e in media.external_ids if e.provider.startswith("isbn")}
    assert isbns == {"isbn13": ISBN_DUNE, "isbn10": "0000000000"}


async def test_an_isbn_only_one_provider_knows_is_still_added(
    session: AsyncSession, world: BookWorld
) -> None:
    world.details[("googlebooks", DUNE_GB)] = gb_dune(cross_references={})
    svc = make_service(world)
    await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)
    media = (await svc.materialize(session, "googlebooks", DUNE_GB, MediaType.BOOK)).media
    assert ("isbn13", ISBN_DUNE) in ids_of(media)


# --- priority overrides -----------------------------------------------------------------


async def test_configured_field_priority_overrides_the_book_defaults(
    session: AsyncSession, world: BookWorld
) -> None:
    settings = AggregationSettings(
        field_priority={"description": ["openlibrary"], "counts": ["openlibrary"]}
    )
    svc = make_service(world, settings=settings)
    await svc.materialize(session, "googlebooks", DUNE_GB, MediaType.BOOK)
    media = (await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)).media
    assert media.description == "The desert planet saga (Open Library)."
    assert media.unit_count == 412
    # Groups not overridden keep the book defaults.
    assert media.publisher == "Ace Books"


# --- search -----------------------------------------------------------------------------


async def test_search_collapses_one_book_from_both_providers(world: BookWorld) -> None:
    world.hits[("openlibrary", "dune")] = [
        ol_hit(DUNE_OL, "Dune", isbns=(ISBN10_DUNE,)),
        ol_hit(DUNE_MESSIAH_OL, "Dune Messiah"),
    ]
    world.hits[("googlebooks", "dune")] = [
        gb_hit(DUNE_GB, "Dune", isbns=(ISBN_DUNE,)),
        gb_hit(DUNE_MESSIAH_GB, "Dune Messiah"),
    ]
    outcome = await make_service(world).search("dune", MediaType.BOOK)
    grouped = {frozenset(r.external_id for r in g.results) for g in outcome.groups}
    assert grouped == {
        frozenset({DUNE_OL, DUNE_GB}),
        frozenset({DUNE_MESSIAH_OL, DUNE_MESSIAH_GB}),
    }


async def test_isbn_search_resolves_to_one_result(world: BookWorld) -> None:
    query = "978-0-441-17271-9"
    world.hits[("openlibrary", query)] = [ol_hit(DUNE_OL, "Dune")]
    world.hits[("googlebooks", query)] = [
        gb_hit(DUNE_GB, "Dune"),
        gb_hit("DUPLICATE", "Dune (Duplicate Volume)"),
    ]
    outcome = await make_service(world).search(query, MediaType.BOOK)
    assert len(outcome.groups) == 1
    assert sorted(r.provider for r in outcome.groups[0].results) == [
        "googlebooks",
        "openlibrary",
    ]


async def test_ui_search_by_isbn_gives_one_item_with_both_sources(
    session: AsyncSession, world: BookWorld
) -> None:
    query = ISBN_DUNE
    world.hits[("openlibrary", query)] = [ol_hit(DUNE_OL, "Dune")]
    world.hits[("googlebooks", query)] = [gb_hit(DUNE_GB, "Dune")]
    registry = ProviderRegistry(
        {},
        CLASSES,
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )
    report = await SearchService(registry, AggregationSettings()).search(
        session, 1, query, (MediaType.BOOK,)
    )
    assert len(report.items) == 1
    assert {s.provider for s in report.items[0].sources} == {"openlibrary", "googlebooks"}


# --- refresh ----------------------------------------------------------------------------


async def test_forced_refresh_refetches_and_bypasses_caches(
    session: AsyncSession, world: BookWorld
) -> None:
    clock = Clock()
    svc = make_service(world, clock)
    media = (await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)).media
    await svc.refresh(session, media.id)  # fresh: nothing to do
    assert world.count("openlibrary", "get") == 1

    # Google Books is the preferred description; its synopsis changes at the source.
    world.details[("googlebooks", DUNE_GB)] = gb_dune(description="Revised synopsis.")
    outcome = await refresh_item(session, svc, media.id)
    assert outcome.changed
    assert media.description == "Revised synopsis."
    assert world.count("openlibrary", "get") == 2  # the stored work was asked again
    # Materialise asked both sources with the caches on; the forced refresh asked both again
    # with them bypassed.
    assert world.bypassed == [False, False, True, True]


def test_books_refresh_like_finished_works() -> None:
    policy = RefreshPolicy.from_settings(AggregationSettings())
    assert policy.ttl(RefreshKind.METADATA, ReleaseStatus.FINISHED) == timedelta(days=30)
    assert policy.ttl(RefreshKind.UNITS, ReleaseStatus.FINISHED) == timedelta(days=30)
    refreshed = T0
    assert not policy.is_stale(
        RefreshKind.METADATA, ReleaseStatus.FINISHED, refreshed, now=refreshed + timedelta(days=29)
    )


# --- covers -----------------------------------------------------------------------------


def cover_cache(tmp_path: Path, responses: Mapping[str, bytes]) -> tuple[ImageCache, list[str]]:
    """An image cache whose transport serves ``responses`` keyed by host name."""
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        # The cache pins the connection to the resolved IP and keeps the host in ``Host``.
        host = request.headers.get("host", "")
        requested.append(f"https://{host}{request.url.path}")
        for name, body in responses.items():
            if name == host:
                return httpx.Response(200, content=body, headers={"content-type": "image/png"})
        return httpx.Response(404)

    async def resolver(_host: str) -> list[str]:
        return ["93.184.216.34"]

    return (
        ImageCache(tmp_path / "images", transport=httpx.MockTransport(handler), resolver=resolver),
        requested,
    )


async def test_book_cover_prefers_open_library(
    session: AsyncSession, world: BookWorld, tmp_path: Path
) -> None:
    cache, requested = cover_cache(tmp_path, {"covers.example": PNG, "books.example": PNG})
    svc = make_service(world, images=cache)
    media = (await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)).media
    media = (await svc.materialize(session, "googlebooks", DUNE_GB, MediaType.BOOK)).media
    (cover,) = [i for i in media.images if i.kind is ImageKind.COVER]
    assert cover.url == "https://covers.example/ol-12345-L.jpg"
    assert cover.local_path and cache.exists(cover.local_path)
    assert requested == ["https://covers.example/ol-12345-L.jpg"]


async def test_open_library_placeholder_is_not_cached_and_google_covers_the_book(
    session: AsyncSession, world: BookWorld, tmp_path: Path
) -> None:
    cache, requested = cover_cache(tmp_path, {"covers.example": GIF_1X1, "books.example": PNG})
    svc = make_service(world, images=cache)
    media = (await svc.materialize(session, "openlibrary", DUNE_OL, MediaType.BOOK)).media
    (cover,) = [i for i in media.images if i.kind is ImageKind.COVER]
    assert cover.url == "https://books.example/gb-dune.png"
    assert cover.local_path and cache.exists(cover.local_path)
    assert any("covers.example" in u for u in requested)  # Open Library was asked
    stored = [p for p in (tmp_path / "images").rglob("*") if p.is_file()]
    assert len(stored) == 1  # and its 1x1 placeholder never reached the disk


async def test_placeholder_gif_is_refused_by_the_cache(tmp_path: Path) -> None:
    cache, _ = cover_cache(tmp_path, {"covers.example": GIF_1X1})
    with pytest.raises(ImageFetchError, match="placeholder"):
        await cache.fetch("https://covers.example/missing-L.jpg")
    assert not [p for p in (tmp_path / "images").rglob("*") if p.is_file()]


# --- through the HTTP API with the real providers ----------------------------------------

OL_WORK = {
    "title": "Dune",
    "type": {"key": "/type/work"},
    "description": "The desert planet saga.",
    "first_publish_date": "1965",
    "subjects": ["Science fiction", "Ecology", "Fiction"],
    "covers": [12345],
    "authors": [{"author": {"key": "/authors/OL1A"}}],
}
OL_EDITIONS = {
    "entries": [
        {
            "key": "/books/OL1M",
            "title": "Dune",
            "isbn_13": [ISBN_DUNE],
            "isbn_10": [ISBN10_DUNE],
            "number_of_pages": 412,
            "publishers": ["Ace"],
            "languages": [{"key": "/languages/eng"}],
        }
    ]
}
GB_VOLUME = {
    "id": DUNE_GB,
    "volumeInfo": {
        "title": "Dune",
        "authors": ["Frank Herbert"],
        "publishedDate": "1987-04",
        "description": "<p>A stark desert epic.</p>",
        "industryIdentifiers": [
            {"type": "ISBN_13", "identifier": ISBN_DUNE},
            {"type": "ISBN_10", "identifier": ISBN10_DUNE},
        ],
        "pageCount": 896,
        "publisher": "Ace Books",
        "language": "en",
        "categories": ["Fiction / Science Fiction / General"],
    },
}


class Routes:
    """Hand-written Open Library and Google Books responses, with a request log."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        if host == "openlibrary.org":
            return self._openlibrary(request, path)
        if host == "www.googleapis.com":
            return self._google(request, path)
        return httpx.Response(404)

    @staticmethod
    def _json(body: Any) -> httpx.Response:
        return httpx.Response(
            200, content=json.dumps(body), headers={"content-type": "application/json"}
        )

    def _openlibrary(self, request: httpx.Request, path: str) -> httpx.Response:
        if path == "/search.json":
            q = request.url.params.get("q", "")
            docs = [
                {
                    "key": f"/works/{DUNE_OL}",
                    "title": "Dune",
                    "author_name": ["Frank Herbert"],
                    "isbn": [ISBN_DUNE, ISBN10_DUNE],
                    "first_publish_year": 1965,
                    "cover_i": 12345,
                }
            ]
            if not q.startswith("isbn:"):
                docs.append({"key": f"/works/{DUNE_MESSIAH_OL}", "title": "Dune Messiah"})
            return self._json({"docs": docs})
        if path == f"/works/{DUNE_OL}.json":
            return self._json(OL_WORK)
        if path == f"/works/{DUNE_OL}/editions.json":
            return self._json(OL_EDITIONS)
        if path == "/authors/OL1A.json":
            return self._json({"name": "Frank Herbert"})
        return httpx.Response(404)

    def _google(self, request: httpx.Request, path: str) -> httpx.Response:
        if path.endswith("/volumes"):
            return self._json({"items": [GB_VOLUME]})
        if path.endswith(f"/volumes/{DUNE_GB}"):
            return self._json(GB_VOLUME)
        return httpx.Response(404)

    def count(self, host: str, path: str) -> int:
        return sum(1 for r in self.requests if r.url.host == host and r.url.path == path)


def fast(provider: OpenLibraryProvider | GoogleBooksProvider) -> Any:
    """Drop the real per-second limit (Open Library 1/s, Google Books 2/s) for the test run."""
    provider._http._rate_limiter = RateLimiter(1000, 1.0)
    return provider


@pytest.fixture
def books_api(monkeypatch: pytest.MonkeyPatch) -> Any:
    # Only the two book sources are on; no other provider can be reached from a test.
    for other in ("ANILIST", "JIKAN", "MAL", "MANGADEX", "MANGAUPDATES", "TMDB"):
        monkeypatch.setenv(f"LUMTRACKER_PROVIDERS__{other}__ENABLED", "false")
    monkeypatch.setenv("LUMTRACKER_AGGREGATION__CACHE_IMAGES", "false")  # no image downloads
    routes = Routes()
    transport = httpx.MockTransport(routes.handle)
    with TestClient(create_app(Settings())) as client:
        r = client.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert r.status_code == 201, r.text
        providers: Any = client.app.state.providers  # type: ignore[attr-defined]
        providers._instances["openlibrary"] = fast(OpenLibraryProvider(transport=transport))
        providers._instances["googlebooks"] = fast(GoogleBooksProvider(transport=transport))
        client.routes = routes
        yield client


def test_api_isbn_search_add_and_refresh(books_api: TestClient) -> None:
    c = books_api
    found = c.get("/api/search", params={"q": ISBN_DUNE, "type": "book"}).json()["results"]
    assert len(found) == 1
    assert {s["provider"] for s in found[0]["sources"]} == {"openlibrary", "googlebooks"}

    entry = c.post(
        "/api/library",
        json={"provider": "openlibrary", "external_id": DUNE_OL, "media_type": "book"},
    )
    assert entry.status_code == 201, entry.text
    media_id = entry.json()["media"]["id"]
    detail = c.get(f"/api/media/{media_id}").json()
    assert {(i["provider"], i["external_id"]) for i in detail["external_ids"]} == {
        ("openlibrary", DUNE_OL),
        ("googlebooks", DUNE_GB),
        ("isbn13", ISBN_DUNE),
        ("isbn10", ISBN10_DUNE),
    }
    assert detail["unit_count"] == 896 and detail["publisher"] == "Ace Books"

    # The same book from the other provider is the same media, not a second one.
    again = c.get("/api/search", params={"q": ISBN_DUNE, "type": "book"}).json()["results"]
    assert again[0]["media_id"] == media_id and again[0]["in_library"]

    before = c.routes.count("openlibrary.org", f"/works/{DUNE_OL}.json")
    r = c.post(f"/api/media/{media_id}/refresh")
    assert r.status_code == 200, r.text
    assert c.routes.count("openlibrary.org", f"/works/{DUNE_OL}.json") == before + 1
