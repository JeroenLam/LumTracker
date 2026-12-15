"""Forced refresh of one media item and selection of the items a bulk run covers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.service import AggregationService
from lumtracker.models import LibraryEntry, Media, MediaSource, MediaType, MediaUnit
from lumtracker.models.types import utcnow
from lumtracker.providers.client import bypass_caches

#: The source that reports the most accurate released-chapter number (``docs/providers.md``).
PREFERRED_CHAPTER_SOURCE = "mangaupdates"


class RefreshScope(StrEnum):
    """Which of the user's library items a bulk refresh covers."""

    ALL = "all"
    ANIME = "anime"
    MANGA = "manga"
    MOVIE = "movie"
    SERIES = "series"
    BOOK = "book"
    #: Manga whose latest chapter is missing or does not come from MangaUpdates.
    NEEDS_UPDATE = "needs_update"


@dataclass(slots=True)
class ItemOutcome:
    """What a forced refresh of one item did."""

    changed: bool
    warnings: list[str] = field(default_factory=list)


async def select_media_ids(session: AsyncSession, user_id: int, scope: RefreshScope) -> list[int]:
    """Media ids in the user's library covered by ``scope``, in a stable order."""
    stmt = (
        select(Media.id)
        .join(LibraryEntry, LibraryEntry.media_id == Media.id)
        .where(
            LibraryEntry.user_id == user_id,
            or_(Media.source.is_(None), Media.source != MediaSource.MANUAL),
        )
    )
    if scope is RefreshScope.NEEDS_UPDATE:
        stmt = stmt.where(
            Media.media_type == MediaType.MANGA,
            or_(
                Media.latest_chapter.is_(None),
                Media.latest_chapter_source.is_(None),
                Media.latest_chapter_source != PREFERRED_CHAPTER_SOURCE,
            ),
        )
    elif scope is not RefreshScope.ALL:
        stmt = stmt.where(Media.media_type == MediaType(scope.value))
    return list((await session.execute(stmt.distinct().order_by(Media.id))).scalars().all())


async def _fingerprint(session: AsyncSession, media: Media) -> tuple[Any, ...]:
    """The stored facts a refresh can change (timestamps excluded)."""
    unit_count = await session.scalar(
        select(func.count()).select_from(MediaUnit).where(MediaUnit.media_id == media.id)
    )
    return (
        media.title,
        media.description,
        media.release_status,
        media.start_date,
        media.end_date,
        media.unit_count,
        media.volume_count,
        media.average_score,
        media.latest_chapter,
        media.latest_chapter_source,
        media.latest_chapter_at,
        unit_count,
        frozenset((e.provider, e.external_id) for e in media.external_ids),
        frozenset(g.name for g in media.genres),
    )


async def _pending_unit_ids(session: AsyncSession, media_id: int) -> set[int]:
    rows = await session.scalars(
        select(MediaUnit.id).where(MediaUnit.media_id == media_id, MediaUnit.announced_at.is_(None))
    )
    return set(rows)


async def refresh_item(
    session: AsyncSession,
    aggregation: AggregationService,
    media_id: int,
    *,
    exclude: frozenset[str] = frozenset(),
) -> ItemOutcome:
    """Force-refresh one item: full rebuild, provider caches bypassed, nothing announced.

    Units this run stores are stamped as announced, so backfilling an existing library never
    fires ``new_unit_available``. Units that were already waiting for an announcement before
    the run are left for the regular sweep. Does not commit. Raises whatever the aggregation
    raises (``LookupError``, ``NotFound`` ...); the caller decides what that means.
    """
    media = await session.get(Media, media_id)
    if media is None:
        raise LookupError(f"media {media_id} does not exist")
    before = await _fingerprint(session, media)
    waiting = await _pending_unit_ids(session, media_id)
    with bypass_caches():
        outcome = await aggregation.refresh(session, media_id, force=True, exclude=exclude)
    stored = [i for i in await _pending_unit_ids(session, media_id) if i not in waiting]
    if stored:
        await session.execute(
            update(MediaUnit)
            .where(MediaUnit.id.in_(stored))
            .values(announced_at=utcnow())
            .execution_options(synchronize_session=False)
        )
    return ItemOutcome(await _fingerprint(session, media) != before, list(outcome.warnings))
