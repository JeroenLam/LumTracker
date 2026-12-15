"""How many units of a media item are *out now* (the total progress is measured against).

``Media.unit_count`` is what the provider announces ("24 episodes"), which for a show still
airing is far ahead of what can be watched. Progress, completion and the bars shown to the
user use the *released* count instead, so a completed 16/16 turns into 16/17 when episode 17
airs. This module is the single definition; everything that needs a progress total goes
through :func:`units_out_for` (batched) or :func:`compute_units_out` (pure).

Definition, per media item:

1. **Counted rows** are its ``MediaUnit`` rows of the kind the media is consumed in (episodes
   for anime/series, chapters for manga, the film itself for movies) whose number is a whole
   number (``12.5``-style extras are ignored). When the media has real seasons
   (``season_number > 0``) the specials (season 0) are ignored too, matching how providers
   report the announced total.
2. A row is *out* when ``released_at`` is unknown (null) or not in the future.
3. ``FINISHED`` media: everything is out, so the answer is the announced ``unit_count`` when
   known, else the number of rows.
4. Otherwise, with counted rows: the number of rows that are out. (Providers list the whole
   announced schedule with dates, so future rows are excluded; Jikan lists aired episodes
   only.)
5. Without counted rows: the announced ``unit_count`` (which may be ``None`` = unknown).
6. **Latest chapter** (manga only, ``Media.latest_chapter``): the highest chapter *number* a
   provider (MangaUpdates, else MangaDex) reports as released, for a manga whose total is
   unknown while it runs. Its whole part counts (``12.5`` is a display extra, so it counts as
   12) and it is *never a row count*: scanlation releases repeat per group and have gaps. For
   media that is not ``FINISHED`` it raises the answer of rules 4-5 to at least that number
   (with no counted rows it replaces the announced count, which may be stale or ahead); a
   ``FINISHED`` media keeps rules 3 and only falls back to it when the answer would be
   unknown. Numbers below 1 (chapter 0, prologue extras) are ignored. Anime, series and
   movies never have one, so they are unaffected.

7. **Books** (``MediaType.BOOK``) are always fully released: a book has no ``MediaUnit`` rows
   (progress is a page counter on the library entry), so whatever its release status says the
   answer is the page count (``unit_count``, ``None`` while unknown) and nothing ever waits.

Known limit: AniList pads anime without a stored schedule with undated rows up to the
announced count; those count as out (null = out), so such a show reads as fully released.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Integer, and_, case, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from lumtracker.models import Media, MediaType, MediaUnit, ReleaseStatus, UnitKind
from lumtracker.models.types import utcnow

#: The unit kind each media type is consumed in.
PROGRESS_KIND: Mapping[MediaType, UnitKind] = {
    MediaType.ANIME: UnitKind.EPISODE,
    MediaType.SERIES: UnitKind.EPISODE,
    MediaType.MANGA: UnitKind.CHAPTER,
    MediaType.MOVIE: UnitKind.MOVIE,
    MediaType.BOOK: UnitKind.PAGE,
}


@dataclass(frozen=True, slots=True)
class UnitRows:
    """Counted unit rows of one media item (see the module docstring for what counts)."""

    total: int
    out: int
    #: Latest ``first_seen_at`` among the rows that are out (``None`` without any).
    newest_seen: datetime | None = None


def whole_chapters(latest_chapter: float | None) -> int | None:
    """The whole chapters behind a latest-chapter number (``12.5`` -> 12); ``None`` below 1."""
    if latest_chapter is None or not math.isfinite(latest_chapter) or latest_chapter < 1:
        return None
    return math.floor(latest_chapter)


def latest_chapter_of(media: Media) -> float | None:
    """The stored latest chapter of ``media`` when it counts (manga only), else ``None``."""
    return media.latest_chapter if media.media_type is MediaType.MANGA else None


def compute_units_out(
    release_status: ReleaseStatus,
    unit_count: int | None,
    rows: UnitRows | None,
    latest_chapter: float | None = None,
) -> int | None:
    """The released-unit count from already-gathered facts; ``None`` when unknown."""
    counted = rows if rows is not None and rows.total > 0 else None
    latest = whole_chapters(latest_chapter)
    if release_status is ReleaseStatus.FINISHED:
        if unit_count is not None:
            return unit_count
        if counted:
            return counted.out
        return latest
    if latest is not None:
        return max(counted.out, latest) if counted else latest
    if counted:
        return counted.out
    return unit_count


async def unit_rows_for(
    session: AsyncSession, medias: Iterable[Media], *, now: datetime | None = None
) -> dict[int, UnitRows]:
    """Counted unit rows per media id, in one grouped query (media without rows are absent)."""
    kinds = {m.id: PROGRESS_KIND[m.media_type] for m in medias}
    if not kinds:
        return {}
    now = now or utcnow()
    is_out = or_(MediaUnit.released_at.is_(None), MediaUnit.released_at <= now)
    # Group on "is a real season" so specials can be dropped when real seasons exist.
    seasoned = MediaUnit.season_number > 0
    query = (
        select(
            MediaUnit.media_id,
            MediaUnit.kind,
            seasoned,
            func.count(),
            func.sum(case((is_out, 1), else_=0)),
            func.max(case((is_out, MediaUnit.first_seen_at))),
        )
        .where(
            MediaUnit.media_id.in_(kinds),
            MediaUnit.kind.in_(set(kinds.values())),
            cast(MediaUnit.number, Integer) == MediaUnit.number,  # whole numbers only
        )
        .group_by(MediaUnit.media_id, MediaUnit.kind, seasoned)
    )
    groups: dict[int, dict[bool, UnitRows]] = {}
    for media_id, kind, is_seasoned, total, out, newest in await session.execute(query):
        if kind is not kinds[media_id]:
            continue
        groups.setdefault(media_id, {})[bool(is_seasoned)] = UnitRows(
            total=int(total), out=int(out or 0), newest_seen=_aware(newest)
        )
    return {
        media_id: by_flag[True] if True in by_flag else by_flag[False]
        for media_id, by_flag in groups.items()
    }


def _aware(value: object) -> datetime | None:
    """``max()`` over a CASE loses the column type, so SQLite hands back a string."""
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    assert isinstance(value, datetime)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def units_out_for(
    session: AsyncSession, medias: Iterable[Media], *, now: datetime | None = None
) -> dict[int, int | None]:
    """Released-unit count for each media item (``None`` = unknown), batched."""
    medias = list(medias)
    rows = await unit_rows_for(session, medias, now=now)
    return {
        m.id: m.unit_count
        if m.media_type is MediaType.BOOK
        else compute_units_out(m.release_status, m.unit_count, rows.get(m.id), latest_chapter_of(m))
        for m in medias
    }


@dataclass(frozen=True, slots=True)
class NextRelease:
    """The earliest unit of a media item that is dated in the future."""

    released_at: datetime
    unit_number: float
    season_number: int


async def next_releases_for(
    session: AsyncSession, medias: Iterable[Media], *, now: datetime | None = None
) -> dict[int, NextRelease]:
    """Earliest future-dated counted unit per media id, in one query (none known = absent).

    Counted units follow the same rules as :func:`unit_rows_for`: the media's own unit kind,
    whole numbers only, and the specials ignored when the media has real seasons.
    """
    kinds = {m.id: PROGRESS_KIND[m.media_type] for m in medias}
    if not kinds:
        return {}
    now = now or utcnow()
    other = aliased(MediaUnit)
    has_seasons = exists().where(
        and_(
            other.media_id == MediaUnit.media_id,
            other.kind == MediaUnit.kind,
            other.season_number > 0,
        )
    )
    rank = (
        func.row_number()
        .over(
            partition_by=(MediaUnit.media_id, MediaUnit.kind),
            order_by=(MediaUnit.released_at, MediaUnit.season_number, MediaUnit.number),
        )
        .label("rank")
    )
    ranked = (
        select(
            MediaUnit.media_id.label("media_id"),
            MediaUnit.kind.label("kind"),
            MediaUnit.released_at.label("released_at"),
            MediaUnit.number.label("number"),
            MediaUnit.season_number.label("season_number"),
            rank,
        )
        .where(
            MediaUnit.media_id.in_(kinds),
            MediaUnit.kind.in_(set(kinds.values())),
            cast(MediaUnit.number, Integer) == MediaUnit.number,
            MediaUnit.released_at > now,
            or_(MediaUnit.season_number > 0, ~has_seasons),
        )
        .subquery()
    )
    result: dict[int, NextRelease] = {}
    for media_id, kind, released_at, number, season in await session.execute(
        select(
            ranked.c.media_id,
            ranked.c.kind,
            ranked.c.released_at,
            ranked.c.number,
            ranked.c.season_number,
        ).where(ranked.c.rank == 1)
    ):
        if kind is not kinds[media_id]:
            continue
        when = _aware(released_at)
        assert when is not None
        result[media_id] = NextRelease(when, float(number), int(season))
    return result
