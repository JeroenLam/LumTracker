"""Tests for the aggregation service, driven by a scripted world of fake providers."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.images import ImageCache
from lumtracker.aggregation.policy import RefreshKind
from lumtracker.aggregation.service import AggregationService
from lumtracker.config import AggregationSettings, ProviderConfig
from lumtracker.db import create_engine, create_session_factory, run_migrations
from lumtracker.models import (
    ExternalId,
    Genre,
    Media,
    MediaRelation,
    MediaType,
    MediaUnit,
    Tag,
)
from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaFormat,
    RelationType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
)
from lumtracker.providers import (
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderCapabilities,
    ProviderConfigError,
    ProviderRegistry,
    ProviderUnavailable,
    SearchResult,
    UnitInfo,
)
from lumtracker.providers.dto import CreditDTO, ImageDTO, RelationDTO, TagDTO, TitleDTO

T0 = datetime(2026, 1, 1, 12, tzinfo=UTC)


@dataclass
class World:
    """What every fake provider knows, plus knobs to break them and a call log."""

    details: dict[tuple[str, str], MediaDetails] = field(default_factory=dict)
    hits: dict[str, list[SearchResult]] = field(default_factory=dict)
    units: dict[tuple[str, str], list[UnitInfo]] = field(default_factory=dict)
    broken: set[tuple[str, str]] = field(default_factory=set)  # (provider, method)
    calls: Counter[tuple[str, str]] = field(default_factory=Counter)
    delay: dict[str, float] = field(default_factory=dict)


class Scripted(MetadataProvider):
    """Provider whose behaviour is read from a shared :class:`World`."""

    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME, MediaType.MANGA}), has_units=True
    )

    def __init__(self, options: Mapping[str, Any] | None = None, *, world: World) -> None:
        super().__init__(options)
        self.world = world

    async def _enter(self, method: str) -> None:
        self.world.calls[(self.name, method)] += 1
        if self.world.delay.get(self.name):
            await asyncio.sleep(self.world.delay[self.name])
        if (self.name, method) in self.world.broken:
            raise ProviderUnavailable("boom", provider=self.name)

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        await self._enter("search")
        return self.world.hits.get(self.name, [])[:limit]

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        await self._enter("get")
        try:
            return self.world.details[(self.name, external_id)]
        except KeyError:
            raise NotFound(external_id, provider=self.name) from None

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        await self._enter("get_units")
        return self.world.units.get((self.name, external_id), [])


class AniList(Scripted):
    name: ClassVar[str] = "anilist"
    display_name: ClassVar[str] = "AniList"


class Jikan(Scripted):
    name: ClassVar[str] = "jikan"
    display_name: ClassVar[str] = "Jikan"


class MangaDexFake(Scripted):
    name: ClassVar[str] = "mangadex"
    display_name: ClassVar[str] = "MangaDex"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.MANGA}), has_units=True
    )


CLASSES: dict[str, type[MetadataProvider]] = {
    "anilist": AniList,
    "jikan": Jikan,
    "mangadex": MangaDexFake,
}


def det(provider: str, ref: str, **kw: Any) -> MediaDetails:
    base: dict[str, Any] = {
        "provider": provider,
        "external_id": ref,
        "media_type": MediaType.ANIME,
        "title": "Sousou no Frieren",
    }
    return MediaDetails(**{**base, **kw})


def hit(provider: str, ref: str, title: str, **kw: Any) -> SearchResult:
    base: dict[str, Any] = {
        "provider": provider,
        "external_id": ref,
        "media_type": MediaType.ANIME,
        "title": title,
    }
    return SearchResult(**{**base, **kw})


def frieren_world() -> World:
    w = World()
    w.details[("anilist", "154587")] = det(
        "anilist",
        "154587",
        description="AniList synopsis",
        format=MediaFormat.TV,
        release_status=ReleaseStatus.RELEASING,
        start_date=date(2023, 9, 29),
        unit_count=28,
        genres=("Adventure", "Fantasy"),
        tags=(TagDTO(name="Elf", rank=80),),
        titles=(
            TitleDTO(kind=TitleKind.ROMAJI, title="Sousou no Frieren"),
            TitleDTO(kind=TitleKind.ENGLISH, title="Frieren: Beyond Journey's End"),
        ),
        credits=(
            CreditDTO(
                name="Madhouse", kind=CreatorKind.COMPANY, role=CreditRole.STUDIO, is_main=True
            ),
        ),
        images=(ImageDTO(kind=ImageKind.COVER, url="https://img.example/al-cover.png"),),
        cross_references={"mal": "52991", "anidb": "17617"},
        url="https://anilist.co/anime/154587",
    )
    w.details[("jikan", "52991")] = det(
        "jikan",
        "52991",
        description="Jikan synopsis",
        format=MediaFormat.TV,
        genres=("fantasy", "Drama"),
        unit_count=28,
        average_score=93.0,
        cross_references={"mal": "52991"},
    )
    w.units[("anilist", "154587")] = [
        UnitInfo(kind=UnitKind.EPISODE, number=n, released_at=T0 + timedelta(days=7 * n))
        for n in (1, 2)
    ]
    w.units[("jikan", "52991")] = [
        UnitInfo(kind=UnitKind.EPISODE, number=1, title="The Journey's End"),
        UnitInfo(kind=UnitKind.EPISODE, number=2, title="It Didn't Have to Be Magic"),
    ]
    return w


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
async def session(tmp_path: Path) -> AsyncIterator[AsyncSession]:
    url = f"sqlite+aiosqlite:///{tmp_path / 'agg.db'}"
    await run_migrations(url)
    engine = create_engine(url)
    try:
        async with create_session_factory(engine)() as s:
            yield s
    finally:
        await engine.dispose()


@pytest.fixture
def world() -> World:
    return frieren_world()


@pytest.fixture
def clock() -> Clock:
    return Clock()


def make_service(
    world: World,
    clock: Clock,
    *,
    configs: Mapping[str, ProviderConfig] | None = None,
    settings: AggregationSettings | None = None,
    images: ImageCache | None = None,
) -> AggregationService:
    registry = ProviderRegistry(
        configs or {},
        CLASSES,
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )
    return AggregationService(
        registry, settings or AggregationSettings(fuzzy_matching=False), images=images, clock=clock
    )


@pytest.fixture
def service(world: World, clock: Clock) -> AggregationService:
    return make_service(world, clock)


# --- materialize: merging -------------------------------------------------------------


async def test_materialize_merges_anilist_and_jikan_via_cross_reference(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    result = await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    await session.commit()
    media = result.media
    assert result.created and result.sources == ["anilist", "jikan"]
    assert media.description == "AniList synopsis"  # anilist outranks jikan
    assert media.average_score == 93.0  # ... but jikan fills the gap
    assert {g.name for g in media.genres} == {"Adventure", "Fantasy", "Drama"}  # case-insensitive
    ids = {(e.provider, e.external_id) for e in media.external_ids}
    assert ids == {("anilist", "154587"), ("mal", "52991"), ("anidb", "17617")}
    assert {t.title for t in media.titles} >= {"Sousou no Frieren", "Frieren: Beyond Journey's End"}
    assert media.release_status is ReleaseStatus.RELEASING
    assert media.metadata_refreshed_at == T0 and media.units_refreshed_at == T0
    assert world.calls[("jikan", "get")] == 1


async def test_units_combine_dates_from_anilist_and_titles_from_jikan(
    session: AsyncSession, service: AggregationService
) -> None:
    media = (await service.materialize(session, "anilist", "154587", MediaType.ANIME)).media
    await session.commit()
    units = (await session.execute(select(MediaUnit).order_by(MediaUnit.number))).scalars().all()
    assert [(u.number, u.title) for u in units] == [
        (1, "The Journey's End"),
        (2, "It Didn't Have to Be Magic"),
    ]
    assert all(u.released_at is not None for u in units) and units[0].media_id == media.id


async def test_materialize_is_idempotent_and_skips_the_network_when_fresh(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    first = await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    await session.commit()
    before = dict(world.calls)
    again = await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    assert again.media.id == first.media.id and not again.created and not again.refreshed
    assert dict(world.calls) == before


async def test_same_work_via_the_other_provider_resolves_to_the_same_media(
    session: AsyncSession, service: AggregationService
) -> None:
    first = await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    await session.commit()
    via_jikan = await service.materialize(session, "jikan", "52991", MediaType.ANIME)  # mal ns
    assert via_jikan.media.id == first.media.id and not via_jikan.created
    assert await session.scalar(select(func.count()).select_from(Media)) == 1


async def test_force_refetches_and_updates(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    first = await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    await session.commit()
    world.details[("anilist", "154587")] = det(
        "anilist", "154587", description="Updated", cross_references={"mal": "52991"}
    )
    again = await service.materialize(session, "anilist", "154587", MediaType.ANIME, force=True)
    await session.commit()
    assert again.media.id == first.media.id and again.refreshed
    assert again.media.description == "Updated"
    assert again.media.genres  # Jikan still contributes genres
    assert await session.scalar(select(func.count()).select_from(Media)) == 1


async def test_refresh_removes_stale_collection_entries(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    first = await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    await session.commit()
    world.details[("anilist", "154587")] = det(
        "anilist",
        "154587",
        genres=("Fantasy",),
        tags=(),
        credits=(),
        titles=(TitleDTO(kind=TitleKind.ROMAJI, title="Sousou no Frieren"),),
        cross_references={"mal": "52991"},
    )
    world.details[("jikan", "52991")] = det("jikan", "52991", cross_references={"mal": "52991"})
    await service.materialize(session, "anilist", "154587", MediaType.ANIME, force=True)
    await session.commit()
    media = first.media
    assert [g.name for g in media.genres] == ["Fantasy"]
    assert media.tag_links == [] and media.credits == []
    assert [t.title for t in media.titles] == ["Sousou no Frieren"]


async def test_shared_genres_tags_and_creators_are_reused(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    world.details[("anilist", "2")] = det(
        "anilist",
        "2",
        title="Other Show",
        genres=("Fantasy",),
        tags=(TagDTO(name="Elf", rank=10),),
        credits=(CreditDTO(name="Madhouse", kind=CreatorKind.COMPANY, role=CreditRole.STUDIO),),
    )
    await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    await service.materialize(session, "anilist", "2", MediaType.ANIME)
    await session.commit()
    assert (
        await session.scalar(select(func.count()).select_from(Genre).where(Genre.name == "Fantasy"))
        == 1
    )
    assert await session.scalar(select(func.count()).select_from(Tag)) == 1


# --- failure handling -----------------------------------------------------------------


async def test_secondary_provider_failure_becomes_a_warning(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    world.broken.add(("jikan", "get"))
    result = await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    assert result.sources == ["anilist"]
    assert any("Jikan" in w for w in result.warnings)
    assert result.media.description == "AniList synopsis"


async def test_secondary_not_found_is_a_warning(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    del world.details[("jikan", "52991")]
    result = await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    assert any("not found" in w for w in result.warnings)


async def test_primary_provider_failure_propagates(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    world.broken.add(("anilist", "get"))
    with pytest.raises(ProviderUnavailable):
        await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    world.broken.clear()
    with pytest.raises(NotFound):
        await service.materialize(session, "anilist", "nope", MediaType.ANIME)
    assert await session.scalar(select(func.count()).select_from(Media)) == 0


async def test_units_failure_does_not_block_and_does_not_stamp_units(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    world.broken |= {("anilist", "get_units"), ("jikan", "get_units")}
    result = await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    assert result.media.units_refreshed_at is None  # will be retried next refresh
    assert any("units unavailable" in w for w in result.warnings)


async def test_provider_timeout_is_a_warning(
    session: AsyncSession, world: World, clock: Clock
) -> None:
    svc = make_service(
        world, clock, settings=AggregationSettings(provider_timeout=0.05, fuzzy_matching=False)
    )
    world.delay["jikan"] = 0.5
    result = await svc.materialize(session, "anilist", "154587", MediaType.ANIME)
    assert any("timed out" in w for w in result.warnings)


async def test_disabled_provider_cannot_be_materialised_from_or_used(
    session: AsyncSession, world: World, clock: Clock
) -> None:
    svc = make_service(world, clock, configs={"jikan": ProviderConfig(enabled=False)})
    with pytest.raises(ProviderConfigError):
        await svc.materialize(session, "jikan", "52991", MediaType.ANIME)
    result = await svc.materialize(session, "anilist", "154587", MediaType.ANIME)
    assert result.sources == ["anilist"] and world.calls[("jikan", "get")] == 0


async def test_unsupported_media_type_rejected(
    session: AsyncSession, service: AggregationService
) -> None:
    from lumtracker.providers import UnsupportedMediaType

    with pytest.raises(UnsupportedMediaType):
        await service.materialize(session, "mangadex", "x", MediaType.ANIME)


# --- fuzzy fallback -------------------------------------------------------------------


@pytest.fixture
def manga_world() -> World:
    w = World()
    w.details[("anilist", "100")] = det(
        "anilist",
        "100",
        media_type=MediaType.MANGA,
        title="Sousou no Frieren",
        format=MediaFormat.MANGA,
        start_date=date(2020, 4, 28),
        cross_references={"mal": "126287"},  # no MangaDex id given
    )
    w.details[("jikan", "126287")] = det(
        "jikan",
        "126287",
        media_type=MediaType.MANGA,
        title="Sousou no Frieren",
        format=MediaFormat.MANGA,
        cross_references={"mal": "126287"},
    )
    return w


def fuzzy_svc(world: World, clock: Clock, **kw: Any) -> AggregationService:
    return make_service(world, clock, settings=AggregationSettings(fuzzy_matching=True, **kw))


async def test_fuzzy_title_match_finds_provider_without_explicit_id(
    session: AsyncSession, manga_world: World, clock: Clock
) -> None:
    manga_world.hits["mangadex"] = [
        hit(
            "mangadex",
            "md-1",
            "Sousou no Frieren",
            media_type=MediaType.MANGA,
            year=2020,
            format=MediaFormat.MANGA,
        )
    ]
    manga_world.details[("mangadex", "md-1")] = det(
        "mangadex",
        "md-1",
        media_type=MediaType.MANGA,
        title="Sousou no Frieren",
        format=MediaFormat.MANGA,
    )
    result = await fuzzy_svc(manga_world, clock).materialize(
        session, "anilist", "100", MediaType.MANGA
    )
    assert result.sources == ["anilist", "jikan", "mangadex"]
    assert {e.provider for e in result.media.external_ids} >= {"mangadex", "anilist", "mal"}


@pytest.mark.parametrize(
    ("title", "year"),
    [
        ("Sousou no Frieren 2", 2020),  # numeric sequel marker
        ("Totally Different", 2020),
        ("Sousou no Frieren", 1999),  # same title, implausible year
    ],
)
async def test_fuzzy_match_rejects_lookalikes(
    session: AsyncSession, manga_world: World, clock: Clock, title: str, year: int
) -> None:
    manga_world.hits["mangadex"] = [
        hit("mangadex", "md-x", title, media_type=MediaType.MANGA, year=year)
    ]
    manga_world.details[("mangadex", "md-x")] = det(
        "mangadex", "md-x", media_type=MediaType.MANGA, title=title
    )
    result = await fuzzy_svc(manga_world, clock).materialize(
        session, "anilist", "100", MediaType.MANGA
    )
    assert "mangadex" not in result.sources
    assert manga_world.calls[("mangadex", "get")] == 0


async def test_fuzzy_matching_can_be_disabled(
    session: AsyncSession, manga_world: World, clock: Clock
) -> None:
    manga_world.hits["mangadex"] = [
        hit("mangadex", "md-1", "Sousou no Frieren", media_type=MediaType.MANGA)
    ]
    result = await make_service(manga_world, clock).materialize(
        session, "anilist", "100", MediaType.MANGA
    )
    assert "mangadex" not in result.sources and manga_world.calls[("mangadex", "search")] == 0


async def test_fuzzy_search_failure_is_a_warning(
    session: AsyncSession, manga_world: World, clock: Clock
) -> None:
    manga_world.broken.add(("mangadex", "search"))
    result = await fuzzy_svc(manga_world, clock).materialize(
        session, "anilist", "100", MediaType.MANGA
    )
    assert any("title search failed" in w for w in result.warnings)


async def test_fuzzy_candidate_details_failure_is_a_warning(
    session: AsyncSession, manga_world: World, clock: Clock
) -> None:
    manga_world.hits["mangadex"] = [
        hit("mangadex", "md-1", "Sousou no Frieren", media_type=MediaType.MANGA)
    ]
    manga_world.broken.add(("mangadex", "get"))
    result = await fuzzy_svc(manga_world, clock).materialize(
        session, "anilist", "100", MediaType.MANGA
    )
    assert "mangadex" not in result.sources and any("MangaDex" in w for w in result.warnings)


async def test_fuzzy_candidate_rejected_when_full_titles_disagree(
    session: AsyncSession, manga_world: World, clock: Clock
) -> None:
    manga_world.hits["mangadex"] = [
        hit("mangadex", "md-1", "Sousou no Frieren", media_type=MediaType.MANGA)
    ]
    manga_world.details[("mangadex", "md-1")] = det(
        "mangadex", "md-1", media_type=MediaType.MANGA, title="Something Else Entirely"
    )
    result = await fuzzy_svc(manga_world, clock).materialize(
        session, "anilist", "100", MediaType.MANGA
    )
    assert "mangadex" not in result.sources


# --- ids, duplicates, media types -----------------------------------------------------


async def test_mal_anime_and_manga_with_the_same_number_coexist(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    world.details[("jikan", "1")] = det(
        "jikan", "1", title="Cowboy Bebop", cross_references={"mal": "1"}
    )
    world.details[("jikan", "1-m")] = det("jikan", "1", media_type=MediaType.MANGA, title="Monster")
    world.details[("jikan", "1")] = det("jikan", "1", title="Cowboy Bebop")
    a = await service.materialize(session, "jikan", "1", MediaType.ANIME)
    # The manga lookup uses the same provider id string but a different media type.
    world.details[("jikan", "1")] = det("jikan", "1", media_type=MediaType.MANGA, title="Monster")
    m = await service.materialize(session, "jikan", "1", MediaType.MANGA)
    await session.commit()
    assert a.media.id != m.media.id
    assert (
        await session.scalar(
            select(func.count()).select_from(ExternalId).where(ExternalId.provider == "mal")
        )
        == 2
    )


async def test_a_local_item_owning_any_shared_id_is_the_same_work(
    session: AsyncSession, service: AggregationService
) -> None:
    """A cross-reference id (here AniDB) identifies the work, so we merge instead of duplicating."""
    other = Media(media_type=MediaType.ANIME, title="Imported earlier from AniDB")
    other.external_ids = [
        ExternalId(media_type=MediaType.ANIME, provider="anidb", external_id="17617")
    ]
    session.add(other)
    await session.commit()
    result = await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    await session.commit()
    assert result.media.id == other.id and not result.created
    assert {e.provider for e in result.media.external_ids} == {"anidb", "anilist", "mal"}
    assert result.media.title == "Sousou no Frieren"


async def test_two_local_items_sharing_ids_picks_the_oldest(
    session: AsyncSession, service: AggregationService
) -> None:
    older = Media(media_type=MediaType.ANIME, title="old")
    older.external_ids = [
        ExternalId(media_type=MediaType.ANIME, provider="anilist", external_id="154587")
    ]
    newer = Media(media_type=MediaType.ANIME, title="new")
    newer.external_ids = [
        ExternalId(media_type=MediaType.ANIME, provider="mal", external_id="52991")
    ]
    session.add_all([older, newer])
    await session.commit()
    result = await service.materialize(session, "anilist", "154587", MediaType.ANIME, force=True)
    assert result.media.id == older.id
    assert any("share external ids" in w for w in result.warnings)
    # newer already owns the mal id, so it cannot also be attached to `older`:
    assert any("mal:52991 already belongs to media" in w for w in result.warnings)
    assert {e.provider for e in older.external_ids} == {"anilist", "anidb"}


async def test_changed_authoritative_id_is_reported(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    media = Media(media_type=MediaType.ANIME, title="x")
    media.external_ids = [
        ExternalId(media_type=MediaType.ANIME, provider="anilist", external_id="154587"),
        ExternalId(media_type=MediaType.ANIME, provider="mal", external_id="OLD"),
    ]
    session.add(media)
    await session.commit()
    result = await service.materialize(session, "anilist", "154587", MediaType.ANIME, force=True)
    assert any("mal id changed OLD -> 52991" in w for w in result.warnings)


# --- relations ------------------------------------------------------------------------


async def test_relations_link_only_to_works_that_exist_locally(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    world.details[("anilist", "9")] = det("anilist", "9", title="Frieren Season 2")
    world.details[("anilist", "154587")] = det(
        "anilist",
        "154587",
        relations=(
            RelationDTO(
                external_id="9", relation_type=RelationType.SEQUEL, media_type=MediaType.ANIME
            ),
            RelationDTO(external_id="404", relation_type=RelationType.SPIN_OFF),
        ),
    )
    sequel = (await service.materialize(session, "anilist", "9", MediaType.ANIME)).media
    main = (await service.materialize(session, "anilist", "154587", MediaType.ANIME)).media
    await session.commit()
    rels = (await session.execute(select(MediaRelation))).scalars().all()
    assert [(r.source_id, r.target_id, r.relation_type) for r in rels] == [
        (main.id, sequel.id, RelationType.SEQUEL)
    ]
    await service.materialize(session, "anilist", "154587", MediaType.ANIME, force=True)
    await session.commit()
    assert (
        await session.scalar(select(func.count()).select_from(MediaRelation)) == 1
    )  # not duplicated


# --- refresh policy -------------------------------------------------------------------


async def test_refresh_does_nothing_while_fresh(
    session: AsyncSession, service: AggregationService, world: World, clock: Clock
) -> None:
    media = (await service.materialize(session, "anilist", "154587", MediaType.ANIME)).media
    await session.commit()
    clock.now = T0 + timedelta(minutes=30)
    before = dict(world.calls)
    result = await service.refresh(session, media.id)
    assert not result.refreshed and dict(world.calls) == before


async def test_refresh_only_units_when_only_units_are_stale(
    session: AsyncSession, service: AggregationService, world: World, clock: Clock
) -> None:
    media = (await service.materialize(session, "anilist", "154587", MediaType.ANIME)).media
    await session.commit()
    clock.now = T0 + timedelta(hours=2)  # releasing: units TTL 1h, metadata TTL 6h
    assert service.is_stale(media, RefreshKind.UNITS) and not service.is_stale(
        media, RefreshKind.METADATA
    )
    world.units[("anilist", "154587")].append(
        UnitInfo(kind=UnitKind.EPISODE, number=3, released_at=T0 + timedelta(days=21))
    )
    gets_before = world.calls[("anilist", "get")]
    result = await service.refresh(session, media.id)
    await session.commit()
    assert result.refreshed and world.calls[("anilist", "get")] == gets_before  # no metadata fetch
    assert await session.scalar(select(func.count()).select_from(MediaUnit)) == 3
    assert media.units_refreshed_at == clock.now


async def test_refresh_refetches_metadata_when_stale(
    session: AsyncSession, service: AggregationService, world: World, clock: Clock
) -> None:
    media = (await service.materialize(session, "anilist", "154587", MediaType.ANIME)).media
    await session.commit()
    clock.now = T0 + timedelta(hours=7)
    world.details[("anilist", "154587")] = det(
        "anilist", "154587", description="Newer", cross_references={"mal": "52991"}
    )
    result = await service.refresh(session, media.id)
    assert (
        result.refreshed
        and media.description == "Newer"
        and media.metadata_refreshed_at == clock.now
    )


async def test_refresh_unknown_media(session: AsyncSession, service: AggregationService) -> None:
    with pytest.raises(LookupError):
        await service.refresh(session, 999)


async def test_units_are_never_deleted_when_a_provider_drops_them(
    session: AsyncSession, service: AggregationService, world: World
) -> None:
    await service.materialize(session, "anilist", "154587", MediaType.ANIME)
    await session.commit()
    world.units[("anilist", "154587")] = []
    world.units[("jikan", "52991")] = [UnitInfo(kind=UnitKind.EPISODE, number=1, title="Renamed")]
    await service.materialize(session, "anilist", "154587", MediaType.ANIME, force=True)
    await session.commit()
    units = (await session.execute(select(MediaUnit).order_by(MediaUnit.number))).scalars().all()
    assert [(u.number, u.title) for u in units] == [
        (1, "Renamed"),
        (2, "It Didn't Have to Be Magic"),
    ]


async def test_settings_ttl_overrides_apply(
    session: AsyncSession, world: World, clock: Clock
) -> None:
    svc = make_service(
        world,
        clock,
        settings=AggregationSettings(fuzzy_matching=False, metadata_ttl_hours={"releasing": 100}),
    )
    media = (await svc.materialize(session, "anilist", "154587", MediaType.ANIME)).media
    clock.now = T0 + timedelta(hours=50)
    assert not svc.is_stale(media, RefreshKind.METADATA)


# --- images ---------------------------------------------------------------------------

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def image_cache(tmp_path: Path, *, fail: bool = False) -> tuple[ImageCache, list[str]]:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return (
            httpx.Response(500)
            if fail
            else httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
        )

    async def resolver(host: str) -> list[str]:
        return ["93.184.216.34"]

    return ImageCache(
        tmp_path / "images", transport=httpx.MockTransport(handler), resolver=resolver
    ), requested


async def test_cover_is_cached_locally_and_reused(
    session: AsyncSession, world: World, clock: Clock, tmp_path: Path
) -> None:
    cache, requested = image_cache(tmp_path)
    svc = make_service(world, clock, images=cache)
    media = (await svc.materialize(session, "anilist", "154587", MediaType.ANIME)).media
    (image,) = media.images
    assert image.local_path and cache.exists(image.local_path)
    await svc.materialize(session, "anilist", "154587", MediaType.ANIME, force=True)
    assert len(requested) == 1  # already cached, not downloaded again
    assert media.images[0].local_path == image.local_path


async def test_image_failure_never_breaks_the_import(
    session: AsyncSession,
    world: World,
    clock: Clock,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    cache, _ = image_cache(tmp_path, fail=True)
    media = (
        await make_service(world, clock, images=cache).materialize(
            session, "anilist", "154587", MediaType.ANIME
        )
    ).media
    assert media.images[0].local_path is None and "Could not cache image" in caplog.text


async def test_image_caching_can_be_disabled(
    session: AsyncSession, world: World, clock: Clock, tmp_path: Path
) -> None:
    cache, requested = image_cache(tmp_path)
    svc = make_service(
        world,
        clock,
        images=cache,
        settings=AggregationSettings(cache_images=False, fuzzy_matching=False),
    )
    await svc.materialize(session, "anilist", "154587", MediaType.ANIME)
    assert requested == []


# --- search ---------------------------------------------------------------------------


@pytest.fixture
def search_world() -> World:
    w = World()
    w.hits["anilist"] = [
        hit("anilist", "1", "Sousou no Frieren", year=2023, format=MediaFormat.TV),
        hit("anilist", "2", "Sousou no Frieren: Side Story", year=2024),
    ]
    w.hits["jikan"] = [
        hit("jikan", "10", "Sousou no Frieren", year=2023, format=MediaFormat.TV),
        hit("jikan", "11", "Completely Other Show", year=2010),
    ]
    return w


async def test_search_dedupes_across_providers_and_prefers_priority(
    search_world: World, clock: Clock
) -> None:
    out = await make_service(search_world, clock).search("frieren", MediaType.ANIME)
    titles = [(g.primary.provider, g.primary.title, len(g.results)) for g in out.groups]
    assert titles[0] == ("anilist", "Sousou no Frieren", 2)  # merged with jikan's hit
    assert [r.provider for r in out.groups[0].results] == ["anilist", "jikan"]
    assert len(out.groups) == 3  # the dupe collapsed; side story and other show remain
    assert [(o.provider, o.ok, o.count) for o in out.providers] == [
        ("anilist", True, 2),
        ("jikan", True, 2),
    ]


async def test_search_reports_a_failing_provider_but_returns_the_rest(
    search_world: World, clock: Clock
) -> None:
    search_world.broken.add(("jikan", "search"))
    out = await make_service(search_world, clock).search("frieren", MediaType.ANIME)
    status = {o.provider: o for o in out.providers}
    assert status["jikan"].ok is False and "boom" in (status["jikan"].error or "")
    assert status["anilist"].ok and len(out.groups) == 2


async def test_search_times_out_a_slow_provider(search_world: World, clock: Clock) -> None:
    search_world.delay["jikan"] = 0.5
    svc = make_service(search_world, clock, settings=AggregationSettings(provider_timeout=0.05))
    out = await svc.search("frieren", MediaType.ANIME)
    assert {o.provider: o.error for o in out.providers}["jikan"] == "timed out after 0.05s"
    assert len(out.groups) == 2


async def test_search_limit_and_disabled_providers(search_world: World, clock: Clock) -> None:
    svc = make_service(search_world, clock, configs={"jikan": ProviderConfig(enabled=False)})
    out = await svc.search("frieren", MediaType.ANIME, limit=1)
    assert len(out.groups) == 1 and [o.provider for o in out.providers] == ["anilist"]
    assert search_world.calls[("jikan", "search")] == 0


async def test_search_only_asks_providers_serving_the_media_type(
    search_world: World, clock: Clock
) -> None:
    out = await make_service(search_world, clock).search("x", MediaType.MANGA)
    assert {o.provider for o in out.providers} == {"anilist", "jikan", "mangadex"}
    out2 = await make_service(search_world, clock).search("x", MediaType.MOVIE)
    assert out2.groups == [] and out2.providers == []


async def test_search_same_provider_hits_are_never_merged(
    search_world: World, clock: Clock
) -> None:
    search_world.hits = {
        "anilist": [hit("anilist", "1", "Frieren"), hit("anilist", "2", "Frieren")],
    }
    out = await make_service(search_world, clock).search("frieren", MediaType.ANIME)
    assert len(out.groups) == 2 and all(len(g.results) == 1 for g in out.groups)


# --- app wiring -----------------------------------------------------------------------


def test_app_exposes_the_aggregation_service(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from lumtracker.config import Settings
    from lumtracker.main import create_app

    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app):
        assert isinstance(app.state.aggregation, AggregationService)
        assert app.state.images is not None and app.state.images.root == tmp_path / "images"


def test_image_cache_can_be_disabled_in_settings(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from lumtracker.config import Settings
    from lumtracker.main import create_app

    settings = Settings(data_dir=tmp_path, aggregation=AggregationSettings(cache_images=False))
    app = create_app(settings)
    with TestClient(app):
        assert app.state.images is None
