"""Latest released chapter: provider priority, fallback order and persistence (issue #58)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.merge import FieldPriorities, pick_latest_chapter
from lumtracker.aggregation.service import AggregationService
from lumtracker.config import AggregationSettings
from lumtracker.db import create_engine, create_session_factory, run_migrations
from lumtracker.library.released import units_out_for
from lumtracker.models import MediaType, UnitKind
from lumtracker.models.enums import MediaFormat, ReleaseStatus
from lumtracker.providers import (
    LatestChapter,
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderCapabilities,
    ProviderRegistry,
    ProviderUnavailable,
    SearchResult,
    UnitInfo,
)
from test_aggregation_service import Clock, World

T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
DATE_MU = T0 - timedelta(days=2)
DATE_MD = T0 - timedelta(days=5)
MD_ID = "801513ba-a712-498c-8f57-cae55b38cc92"


@dataclass
class ChapterWorld(World):
    latest: dict[tuple[str, str], LatestChapter | None] = field(default_factory=dict)
    latest_broken: set[str] = field(default_factory=set)
    latest_calls: list[tuple[str, str]] = field(default_factory=list)


class _Manga(MetadataProvider):
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.MANGA}), has_units=True, has_latest_chapter=True
    )

    def __init__(self, options: Mapping[str, Any] | None = None, *, world: ChapterWorld) -> None:
        super().__init__(options)
        self.world = world

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        return self.world.hits.get(self.name, [])[:limit]

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.world.calls[(self.name, "get")] += 1
        try:
            return self.world.details[(self.name, external_id)]
        except KeyError:
            raise NotFound(external_id, provider=self.name) from None

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        return self.world.units.get((self.name, external_id), [])

    async def latest_chapter(self, external_id: str, media_type: MediaType) -> LatestChapter | None:
        self.world.latest_calls.append((self.name, external_id))
        if self.name in self.world.latest_broken:
            raise ProviderUnavailable("down", provider=self.name)
        return self.world.latest.get((self.name, external_id))


class AniListFake(_Manga):
    name: ClassVar[str] = "anilist"
    display_name: ClassVar[str] = "AniList"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.MANGA, MediaType.ANIME}), has_units=False
    )


class MangaDexFake(_Manga):
    name: ClassVar[str] = "mangadex"
    display_name: ClassVar[str] = "MangaDex"


class MangaUpdatesFake(_Manga):
    name: ClassVar[str] = "mangaupdates"
    display_name: ClassVar[str] = "MangaUpdates"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.MANGA}), has_latest_chapter=True, default_priority=130
    )


CLASSES: dict[str, type[MetadataProvider]] = {
    "anilist": AniListFake,
    "mangadex": MangaDexFake,
    "mangaupdates": MangaUpdatesFake,
}


def latest(provider: str, number: float, released: datetime | None = None) -> LatestChapter:
    return LatestChapter(provider=provider, number=number, released_at=released)


def manga_details(provider: str, ref: str, **kw: Any) -> MediaDetails:
    base: dict[str, Any] = {
        "provider": provider,
        "external_id": ref,
        "media_type": MediaType.MANGA,
        "title": "Sample Quest",
        "format": MediaFormat.MANGA,
        "release_status": ReleaseStatus.RELEASING,
    }
    return MediaDetails(**{**base, **kw})


def manga_world(*, mu_id: str | None = "100", md: bool = True) -> ChapterWorld:
    """AniList knows the manga and (optionally) its MangaUpdates / MangaDex ids."""
    w = ChapterWorld()
    refs = {"mangadex": MD_ID} if md else {}
    if mu_id:
        refs["mangaupdates"] = mu_id
    w.details[("anilist", "1")] = manga_details("anilist", "1", cross_references=refs)
    w.details[("mangadex", MD_ID)] = manga_details("mangadex", MD_ID)
    if mu_id:
        w.details[("mangaupdates", mu_id)] = manga_details("mangaupdates", mu_id)
    w.units[("mangadex", MD_ID)] = [
        UnitInfo(kind=UnitKind.CHAPTER, number=n, released_at=T0 - timedelta(days=30 - n))
        for n in (1, 2, 3)
    ]
    return w


@pytest.fixture
async def session(tmp_path: Path) -> AsyncIterator[AsyncSession]:
    url = f"sqlite+aiosqlite:///{tmp_path / 'latest.db'}"
    await run_migrations(url)
    engine = create_engine(url)
    try:
        async with create_session_factory(engine)() as s:
            yield s
    finally:
        await engine.dispose()


def make_service(
    world: ChapterWorld,
    clock: Clock,
    *,
    settings: AggregationSettings | None = None,
    classes: Mapping[str, type[MetadataProvider]] | None = None,
) -> AggregationService:
    registry = ProviderRegistry(
        {},
        dict(classes or CLASSES),
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )
    return AggregationService(
        registry, settings or AggregationSettings(fuzzy_matching=False), clock=clock
    )


@pytest.fixture
def clock() -> Clock:
    clock = Clock()
    clock.now = T0
    return clock


async def add(service: AggregationService, session: AsyncSession) -> Any:
    media = (await service.materialize(session, "anilist", "1", MediaType.MANGA)).media
    await session.commit()
    return media


# --- pure picking -----------------------------------------------------------------------


def test_pick_prefers_mangaupdates_even_when_mangadex_is_higher() -> None:
    priorities = FieldPriorities(("mangadex", "mangaupdates"), {"latest_chapter": ["mangaupdates"]})
    found = {"mangadex": latest("mangadex", 2000), "mangaupdates": latest("mangaupdates", 1123)}
    picked = pick_latest_chapter(found, priorities)
    assert picked is not None and picked.provider == "mangaupdates"
    only_md = pick_latest_chapter({"mangadex": found["mangadex"]}, priorities)
    assert only_md is not None and only_md.provider == "mangadex"
    assert pick_latest_chapter({}, priorities) is None


# --- aggregation ------------------------------------------------------------------------


async def test_mangaupdates_wins_over_mangadex(session: AsyncSession, clock: Clock) -> None:
    w = manga_world()
    w.latest[("mangaupdates", "100")] = latest("mangaupdates", 1123, DATE_MU)
    w.latest[("mangadex", MD_ID)] = latest("mangadex", 1100, DATE_MD)
    media = await add(make_service(w, clock), session)
    assert media.latest_chapter == 1123
    assert media.latest_chapter_source == "mangaupdates"
    assert media.latest_chapter_at == DATE_MU
    assert {e.provider: e.external_id for e in media.external_ids}["mangaupdates"] == "100"
    # three chapter rows exist but the released total follows the highest number
    assert (await units_out_for(session, [media]))[media.id] == 1123


async def test_mangadex_is_the_fallback_without_a_mangaupdates_match(
    session: AsyncSession, clock: Clock
) -> None:
    w = manga_world(mu_id=None)
    w.latest[("mangadex", MD_ID)] = latest("mangadex", 98.5, DATE_MD)
    media = await add(make_service(w, clock), session)
    assert (media.latest_chapter, media.latest_chapter_source) == (98.5, "mangadex")
    assert all(p != "mangaupdates" for p, _ in w.latest_calls)
    assert (await units_out_for(session, [media]))[media.id] == 98


async def test_a_declining_mangaupdates_falls_back_to_mangadex(
    session: AsyncSession, clock: Clock
) -> None:
    w = manga_world()  # MangaUpdates knows the series but has no usable number (restart)
    w.latest[("mangadex", MD_ID)] = latest("mangadex", 300)
    media = await add(make_service(w, clock), session)
    assert (media.latest_chapter, media.latest_chapter_source) == (300, "mangadex")


async def test_no_match_anywhere_keeps_the_current_behaviour(
    session: AsyncSession, clock: Clock
) -> None:
    w = manga_world(mu_id=None)
    media = await add(make_service(w, clock), session)
    assert media.latest_chapter is None
    assert media.latest_chapter_source is None and media.latest_chapter_at is None
    assert (await units_out_for(session, [media]))[media.id] == 3  # the three chapter rows


async def test_a_failing_source_is_a_warning_and_the_other_is_used(
    session: AsyncSession, clock: Clock
) -> None:
    w = manga_world()
    w.latest_broken.add("mangaupdates")
    w.latest[("mangadex", MD_ID)] = latest("mangadex", 50)
    result = await make_service(w, clock).materialize(session, "anilist", "1", MediaType.MANGA)
    assert result.media.latest_chapter == 50
    assert any("MangaUpdates: latest chapter unavailable" in x for x in result.warnings)


async def test_mangaupdates_is_found_by_title_when_no_id_is_known(
    session: AsyncSession, clock: Clock
) -> None:
    w = manga_world(mu_id=None)
    w.details[("mangaupdates", "200")] = manga_details("mangaupdates", "200")
    w.hits["mangaupdates"] = [
        SearchResult(
            provider="mangaupdates",
            external_id="200",
            media_type=MediaType.MANGA,
            title="Sample Quest",
            format=MediaFormat.MANGA,
        )
    ]
    w.latest[("mangaupdates", "200")] = latest("mangaupdates", 77)
    service = make_service(w, clock, settings=AggregationSettings(fuzzy_matching=True))
    media = await add(service, session)
    assert (media.latest_chapter, media.latest_chapter_source) == (77, "mangaupdates")
    assert {e.provider: e.external_id for e in media.external_ids}["mangaupdates"] == "200"


async def test_a_lower_number_from_another_source_does_not_lower_the_stored_one(
    session: AsyncSession, clock: Clock
) -> None:
    w = manga_world()
    w.latest[("mangaupdates", "100")] = latest("mangaupdates", 1123, DATE_MU)
    service = make_service(w, clock)
    media = await add(service, session)
    # MangaUpdates goes quiet and MangaDex (behind) answers: keep 1123
    del w.latest[("mangaupdates", "100")]
    w.latest[("mangadex", MD_ID)] = latest("mangadex", 1000)
    clock.now = T0 + timedelta(hours=2)
    await service.refresh(session, media.id)
    assert (media.latest_chapter, media.latest_chapter_source) == (1123, "mangaupdates")
    # the same source reporting a lower number is a correction and is taken
    w.latest[("mangaupdates", "100")] = latest("mangaupdates", 1120)
    clock.now = T0 + timedelta(hours=4)
    await service.refresh(session, media.id)
    assert media.latest_chapter == 1120


async def test_units_refresh_updates_the_latest_chapter(
    session: AsyncSession, clock: Clock
) -> None:
    w = manga_world()
    w.latest[("mangaupdates", "100")] = latest("mangaupdates", 10, DATE_MU)
    service = make_service(w, clock)
    media = await add(service, session)
    w.latest[("mangaupdates", "100")] = latest("mangaupdates", 11, T0)
    clock.now = T0 + timedelta(hours=2)  # releasing: units are stale, metadata is not
    result = await service.refresh(session, media.id)
    assert result.refreshed and "mangaupdates" in result.sources
    assert (media.latest_chapter, media.latest_chapter_at) == (11, T0)
    assert w.calls[("anilist", "get")] == 1  # no metadata refetch


async def test_without_unit_sources_the_latest_chapter_marks_units_fresh(
    session: AsyncSession, clock: Clock
) -> None:
    classes = {"anilist": AniListFake, "mangaupdates": MangaUpdatesFake}
    w = manga_world(md=False)
    w.latest[("mangaupdates", "100")] = latest("mangaupdates", 10)
    service = make_service(w, clock, classes=classes)
    media = await add(service, session)
    assert media.units_refreshed_at == T0
    w.latest[("mangaupdates", "100")] = latest("mangaupdates", 12)
    clock.now = T0 + timedelta(hours=2)
    result = await service.refresh(session, media.id)
    assert result.refreshed and media.latest_chapter == 12
    assert media.units_refreshed_at == clock.now  # not refreshed again on the next run


async def test_field_priority_can_prefer_mangadex(session: AsyncSession, clock: Clock) -> None:
    w = manga_world()
    w.latest[("mangaupdates", "100")] = latest("mangaupdates", 1123)
    w.latest[("mangadex", MD_ID)] = latest("mangadex", 1100)
    settings = AggregationSettings(
        fuzzy_matching=False, field_priority={"latest_chapter": ["mangadex"]}
    )
    media = await add(make_service(w, clock, settings=settings), session)
    assert (media.latest_chapter, media.latest_chapter_source) == (1123 - 23, "mangadex")


async def test_anime_never_asks_for_a_latest_chapter(session: AsyncSession, clock: Clock) -> None:
    w = manga_world()
    w.details[("anilist", "9")] = manga_details(
        "anilist",
        "9",
        media_type=MediaType.ANIME,
        format=MediaFormat.TV,
        cross_references={"mangaupdates": "100"},
    )
    service = make_service(w, clock)
    media = (await service.materialize(session, "anilist", "9", MediaType.ANIME)).media
    assert media.latest_chapter is None and w.latest_calls == []
