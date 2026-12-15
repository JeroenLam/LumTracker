"""Tests for the domain model, run against the real migrated schema."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from lumtracker.db import create_engine, create_session_factory, run_migrations
from lumtracker.models import (
    Creator,
    CreatorKind,
    CreditRole,
    ExternalId,
    Genre,
    ImageKind,
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaCredit,
    MediaFormat,
    MediaImage,
    MediaRelation,
    MediaTag,
    MediaTitle,
    MediaType,
    MediaUnit,
    ProgressSource,
    RelationType,
    ReleaseStatus,
    Tag,
    TitleKind,
    UnitKind,
    UnitProgress,
    User,
)
from lumtracker.models.types import UTCDateTime


@pytest.fixture
async def session(tmp_path: Path) -> AsyncIterator[AsyncSession]:
    url = f"sqlite+aiosqlite:///{tmp_path / 'models.db'}"
    await run_migrations(url)
    engine = create_engine(url)
    try:
        async with create_session_factory(engine)() as s:
            yield s
    finally:
        await engine.dispose()


def make_anime(title: str = "Frieren") -> Media:
    return Media(media_type=MediaType.ANIME, format=MediaFormat.TV, title=title)


async def make_entry(session: AsyncSession, media: Media | None = None) -> LibraryEntry:
    user = User(username="alice")
    media = media or make_anime()
    session.add_all([user, media])
    await session.flush()
    entry = LibraryEntry(user_id=user.id, media_id=media.id)
    session.add(entry)
    await session.flush()
    return entry


# --- Media basics ---------------------------------------------------------------------


async def test_media_defaults_and_roundtrip(session: AsyncSession) -> None:
    media = make_anime()
    session.add(media)
    await session.commit()
    got = (await session.execute(select(Media))).scalar_one()
    assert got.media_type is MediaType.ANIME
    assert got.release_status is ReleaseStatus.NOT_YET_RELEASED
    assert got.is_adult is False
    assert got.created_at.tzinfo is not None
    assert abs(datetime.now(UTC) - got.created_at) < timedelta(seconds=30)


async def test_updated_at_changes_on_update(session: AsyncSession) -> None:
    media = make_anime()
    session.add(media)
    await session.commit()
    first = media.updated_at
    media.title = "Sousou no Frieren"
    await session.commit()
    assert media.updated_at > first


async def test_unit_count_cannot_be_negative(session: AsyncSession) -> None:
    session.add(Media(media_type=MediaType.ANIME, title="x", unit_count=-1))
    with pytest.raises(IntegrityError):
        await session.flush()


# --- Extensibility --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("media_type", "unit_kind"),
    [
        (MediaType.ANIME, UnitKind.EPISODE),
        (MediaType.MANGA, UnitKind.CHAPTER),
        (MediaType.MOVIE, UnitKind.MOVIE),
        (MediaType.SERIES, UnitKind.EPISODE),
        (MediaType.BOOK, UnitKind.PAGE),
    ],
)
async def test_every_media_type_uses_the_same_schema(
    session: AsyncSession, media_type: MediaType, unit_kind: UnitKind
) -> None:
    media = Media(media_type=media_type, title=f"A {media_type}")
    media.units = [MediaUnit(kind=unit_kind, number=1)]
    session.add(media)
    await session.commit()
    stored = await session.scalar(
        select(Media).where(Media.id == media.id).options(selectinload(Media.units))
    )
    assert stored is not None
    assert stored.media_type is media_type
    assert stored.units[0].kind is unit_kind


async def test_no_check_constraint_on_enum_columns(session: AsyncSession) -> None:
    """A future enum member must not need a migration, so the DB must accept any string."""
    await session.execute(
        text(
            "INSERT INTO media (media_type, release_status, title, is_adult, created_at, updated_at)"
            " VALUES ('podcast', 'finished', 't', 0, '2026-01-01', '2026-01-01')"
        )
    )


# --- Titles / external ids ------------------------------------------------------------


async def test_titles_and_uniqueness(session: AsyncSession) -> None:
    media = make_anime()
    media.titles = [
        MediaTitle(kind=TitleKind.ROMAJI, title="Sousou no Frieren"),
        MediaTitle(kind=TitleKind.ENGLISH, title="Frieren: Beyond Journey's End", language="en"),
    ]
    session.add(media)
    await session.commit()
    media.titles.append(MediaTitle(kind=TitleKind.ROMAJI, title="Sousou no Frieren"))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_external_ids_map_one_to_one_per_provider(session: AsyncSession) -> None:
    a, b = make_anime("A"), make_anime("B")
    a.external_ids = [
        ExternalId(media_type=MediaType.ANIME, provider="anilist", external_id="154587"),
        ExternalId(media_type=MediaType.ANIME, provider="mal", external_id="52991"),
    ]
    session.add_all([a, b])
    await session.commit()
    # The same remote work cannot map to two local items.
    session.add(
        ExternalId(
            media_id=b.id, media_type=MediaType.ANIME, provider="anilist", external_id="154587"
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_media_cannot_have_two_ids_for_one_provider(session: AsyncSession) -> None:
    media = make_anime()
    media.external_ids = [
        ExternalId(media_type=MediaType.ANIME, provider="anilist", external_id="1"),
        ExternalId(media_type=MediaType.ANIME, provider="anilist", external_id="2"),
    ]
    session.add(media)
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_lookup_media_by_external_id(session: AsyncSession) -> None:
    media = make_anime()
    media.external_ids = [ExternalId(media_type=MediaType.ANIME, provider="tmdb", external_id="42")]
    session.add(media)
    await session.commit()
    found = await session.scalar(
        select(Media)
        .join(ExternalId)
        .where(ExternalId.provider == "tmdb", ExternalId.external_id == "42")
    )
    assert found is media


# --- Genres, tags, credits, images -----------------------------------------------------


async def test_genres_are_shared_between_media(session: AsyncSession) -> None:
    fantasy = Genre(name="Fantasy")
    a, b = make_anime("A"), make_anime("B")
    a.genres, b.genres = [fantasy], [fantasy]
    session.add_all([a, b])
    await session.commit()
    assert len((await session.execute(select(Genre))).scalars().all()) == 1
    await session.refresh(fantasy, ["media"])
    assert {m.title for m in fantasy.media} == {"A", "B"}


async def test_tag_rank_range(session: AsyncSession) -> None:
    media, tag = make_anime(), Tag(name="Elf", category="Cast")
    media.tag_links = [MediaTag(tag=tag, rank=101)]
    session.add(media)
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_credits_with_roles(session: AsyncSession) -> None:
    media = make_anime()
    studio = Creator(kind=CreatorKind.COMPANY, name="Madhouse")
    author = Creator(kind=CreatorKind.PERSON, name="Kanehito Yamada")
    media.credits = [
        MediaCredit(creator=studio, role=CreditRole.STUDIO, is_main=True),
        MediaCredit(creator=author, role=CreditRole.AUTHOR),
    ]
    session.add(media)
    await session.commit()
    assert {(c.creator.name, c.role) for c in media.credits} == {
        ("Madhouse", CreditRole.STUDIO),
        ("Kanehito Yamada", CreditRole.AUTHOR),
    }


async def test_creator_kind_name_unique(session: AsyncSession) -> None:
    session.add_all(
        [Creator(kind=CreatorKind.COMPANY, name="X"), Creator(kind=CreatorKind.COMPANY, name="X")]
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()
    session.add_all(
        [Creator(kind=CreatorKind.COMPANY, name="X"), Creator(kind=CreatorKind.PERSON, name="X")]
    )
    await session.flush()  # same name, different kind is fine


async def test_images(session: AsyncSession) -> None:
    media = make_anime()
    media.images = [MediaImage(kind=ImageKind.COVER, url="https://x/c.jpg", provider="anilist")]
    session.add(media)
    await session.commit()
    media.images.append(MediaImage(kind=ImageKind.COVER, url="https://x/c.jpg"))
    with pytest.raises(IntegrityError):
        await session.flush()


# --- Units ----------------------------------------------------------------------------


async def test_units_ordered_and_unique(session: AsyncSession) -> None:
    media = Media(media_type=MediaType.MANGA, title="Manga")
    media.units = [
        MediaUnit(kind=UnitKind.CHAPTER, number=2),
        MediaUnit(kind=UnitKind.CHAPTER, number=1),
        MediaUnit(kind=UnitKind.CHAPTER, number=1.5),
    ]
    session.add(media)
    await session.commit()
    session.expunge_all()  # force a fresh load so the relationship's ORDER BY is exercised
    units = (
        await session.scalar(
            select(Media).where(Media.id == media.id).options(selectinload(Media.units))
        )
    ).units  # type: ignore[union-attr]
    assert [u.number for u in units] == [1, 1.5, 2]
    session.add(MediaUnit(media_id=media.id, kind=UnitKind.CHAPTER, number=2))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_unit_numbers_and_seasons_unique_per_season(session: AsyncSession) -> None:
    media = Media(media_type=MediaType.SERIES, title="Show")
    media.units = [
        MediaUnit(kind=UnitKind.EPISODE, season_number=1, number=1),
        MediaUnit(kind=UnitKind.EPISODE, season_number=2, number=1),  # different season: ok
    ]
    session.add(media)
    await session.commit()


async def test_units_are_not_lazy_loaded(session: AsyncSession) -> None:
    """Units can be huge, so they must be loaded explicitly (guards async lazy-load bugs)."""
    media = make_anime()
    session.add(media)
    await session.commit()
    session.expunge_all()
    stored = (await session.execute(select(Media))).scalar_one()
    with pytest.raises(Exception, match="lazy|raise"):
        _ = stored.units


# --- Relations -------------------------------------------------------------------------


async def test_relations_between_anime_and_manga(session: AsyncSession) -> None:
    anime = make_anime()
    manga = Media(media_type=MediaType.MANGA, title="Frieren (manga)")
    session.add_all([anime, manga])
    await session.flush()
    session.add(
        MediaRelation(source_id=anime.id, target_id=manga.id, relation_type=RelationType.ADAPTATION)
    )
    await session.commit()
    rel = (await session.execute(select(MediaRelation))).scalar_one()
    assert (rel.source_id, rel.target_id) == (anime.id, manga.id)
    assert rel.relation_type is RelationType.ADAPTATION


async def test_self_relation_rejected(session: AsyncSession) -> None:
    media = make_anime()
    session.add(media)
    await session.flush()
    session.add(
        MediaRelation(source_id=media.id, target_id=media.id, relation_type=RelationType.OTHER)
    )
    with pytest.raises(IntegrityError):
        await session.flush()


# --- Library ---------------------------------------------------------------------------


async def test_library_entry_defaults(session: AsyncSession) -> None:
    await make_entry(session)
    await session.commit()
    session.expunge_all()
    entry = (await session.execute(select(LibraryEntry))).scalar_one()
    assert entry.status is LibraryStatus.PLANNING
    assert (entry.progress, entry.repeat_count, entry.score) == (0, 0, None)
    assert entry.media.title == "Frieren"  # eagerly joined


async def test_user_cannot_track_same_media_twice(session: AsyncSession) -> None:
    entry = await make_entry(session)
    session.add(LibraryEntry(user_id=entry.user_id, media_id=entry.media_id))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_two_users_can_track_same_media(session: AsyncSession) -> None:
    entry = await make_entry(session)
    bob = User(username="bob")
    session.add(bob)
    await session.flush()
    session.add(LibraryEntry(user_id=bob.id, media_id=entry.media_id))
    await session.flush()


@pytest.mark.parametrize("field", ["score", "progress", "progress_volumes", "repeat_count"])
@pytest.mark.parametrize("bad", [-1])
async def test_library_entry_numeric_checks(session: AsyncSession, field: str, bad: int) -> None:
    entry = await make_entry(session)
    setattr(entry, field, bad)
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_score_upper_bound(session: AsyncSession) -> None:
    entry = await make_entry(session)
    entry.score = 101
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_entry_dates_and_notes(session: AsyncSession) -> None:
    entry = await make_entry(session)
    entry.status = LibraryStatus.COMPLETED
    entry.started_on, entry.completed_on = date(2026, 1, 1), date(2026, 3, 1)
    entry.notes = "great"
    entry.score = 95
    await session.commit()
    session.expunge_all()
    got = (await session.execute(select(LibraryEntry))).scalar_one()
    assert (got.status, got.score, got.started_on) == (
        LibraryStatus.COMPLETED,
        95,
        date(2026, 1, 1),
    )


async def test_unit_progress_unique_and_sourced(session: AsyncSession) -> None:
    entry = await make_entry(session)
    unit = MediaUnit(media_id=entry.media_id, kind=UnitKind.EPISODE, number=1)
    session.add(unit)
    await session.flush()
    session.add(UnitProgress(entry_id=entry.id, unit_id=unit.id, source=ProgressSource.JELLYFIN))
    await session.flush()
    got = (await session.execute(select(UnitProgress))).scalar_one()
    assert got.source is ProgressSource.JELLYFIN
    assert got.completed_at.tzinfo is not None
    session.add(UnitProgress(entry_id=entry.id, unit_id=unit.id))
    with pytest.raises(IntegrityError):
        await session.flush()


# --- Cascades --------------------------------------------------------------------------


async def test_deleting_media_cascades_everywhere(session: AsyncSession) -> None:
    entry = await make_entry(session)
    media = await session.get(Media, entry.media_id)
    assert media is not None
    other = Media(media_type=MediaType.MANGA, title="Other")
    media.titles = [MediaTitle(kind=TitleKind.NATIVE, title="葬送のフリーレン")]
    media.external_ids = [
        ExternalId(media_type=MediaType.ANIME, provider="anilist", external_id="1")
    ]
    media.genres = [Genre(name="Fantasy")]
    media.images = [MediaImage(kind=ImageKind.COVER, url="u")]
    media.credits = [
        MediaCredit(creator=Creator(kind=CreatorKind.COMPANY, name="S"), role=CreditRole.STUDIO)
    ]
    media.tag_links = [MediaTag(tag=Tag(name="T"), rank=10)]
    session.add(other)
    await session.flush()
    unit = MediaUnit(media_id=media.id, kind=UnitKind.EPISODE, number=1)
    session.add(unit)
    session.add(
        MediaRelation(source_id=media.id, target_id=other.id, relation_type=RelationType.SEQUEL)
    )
    await session.flush()
    session.add(UnitProgress(entry_id=entry.id, unit_id=unit.id))
    await session.commit()

    await session.execute(text("DELETE FROM media WHERE id = :i"), {"i": media.id})
    for table in (
        "media_title",
        "external_id",
        "media_genre",
        "media_image",
        "media_credit",
        "media_tag",
        "media_unit",
        "media_relation",
        "library_entry",
        "unit_progress",
    ):
        count = (await session.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()  # noqa: S608
        assert count == 0, table
    # Shared reference rows survive.
    assert (await session.execute(text("SELECT count(*) FROM genre"))).scalar_one() == 1
    assert (
        await session.execute(text("SELECT count(*) FROM media WHERE id = :i"), {"i": other.id})
    ).scalar_one() == 1


async def test_deleting_user_removes_their_library_only(session: AsyncSession) -> None:
    entry = await make_entry(session)
    await session.commit()
    await session.execute(text("DELETE FROM user WHERE id = :i"), {"i": entry.user_id})
    assert (await session.execute(text("SELECT count(*) FROM library_entry"))).scalar_one() == 0
    assert (await session.execute(text("SELECT count(*) FROM media"))).scalar_one() == 1


# --- UTCDateTime -----------------------------------------------------------------------


async def test_utc_datetime_rejects_naive(session: AsyncSession) -> None:
    session.add(
        Media(media_type=MediaType.ANIME, title="x", metadata_refreshed_at=datetime(2026, 1, 1))
    )
    with pytest.raises(Exception, match="naive"):
        await session.flush()


async def test_utc_datetime_normalises_offsets(session: AsyncSession) -> None:
    plus2 = timezone(timedelta(hours=2))
    media = Media(
        media_type=MediaType.ANIME,
        title="x",
        metadata_refreshed_at=datetime(2026, 1, 1, 12, tzinfo=plus2),
    )
    session.add(media)
    await session.commit()
    session.expunge_all()
    got = (await session.execute(select(Media))).scalar_one()
    assert got.metadata_refreshed_at == datetime(2026, 1, 1, 10, tzinfo=UTC)
    assert got.metadata_refreshed_at is not None
    assert got.metadata_refreshed_at.utcoffset() == timedelta(0)


def test_utc_datetime_none_passthrough() -> None:
    t = UTCDateTime()
    assert t.process_bind_param(None, None) is None  # type: ignore[arg-type]
    assert t.process_result_value(None, None) is None  # type: ignore[arg-type]


async def test_same_external_id_may_exist_for_different_media_types(session: AsyncSession) -> None:
    """MAL anime #1 and MAL manga #1 are different works."""
    anime = make_anime("Cowboy Bebop")
    manga = Media(media_type=MediaType.MANGA, title="Monster")
    anime.external_ids = [ExternalId(media_type=MediaType.ANIME, provider="mal", external_id="1")]
    manga.external_ids = [ExternalId(media_type=MediaType.MANGA, provider="mal", external_id="1")]
    session.add_all([anime, manga])
    await session.commit()  # must not violate the uniqueness constraint


async def test_same_external_id_and_type_still_collides(session: AsyncSession) -> None:
    a, b = make_anime("A"), make_anime("B")
    a.external_ids = [ExternalId(media_type=MediaType.ANIME, provider="mal", external_id="1")]
    session.add_all([a, b])
    await session.commit()
    session.add(
        ExternalId(media_id=b.id, media_type=MediaType.ANIME, provider="mal", external_id="1")
    )
    with pytest.raises(IntegrityError):
        await session.flush()
