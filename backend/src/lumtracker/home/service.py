"""Queries behind ``GET /api/home`` (everything is scoped to one user and batched).

Continue watching
-----------------

A *current* entry is listed when it has at least one released unit left to consume. The
counted units follow :mod:`lumtracker.library.released` (whole-numbered units of the kind the
media is consumed in; specials are ignored when the media has real seasons). Two things
record progress, the entry's ``progress`` counter (the quick +1 and the progress field) and
the per-unit records (marking units, Jellyfin/Plex), so *completed* is whichever is ahead:

* ``marked`` = counted units with a per-unit record;
* ``extra`` = ``max(0, progress - marked)`` units consumed by counter only;
* ``behind`` = released units - (released marked units + ``extra``);
* the **next unit** is the ``extra + 1``-th released unit without a record, in order
  (season, then number). With nothing marked that is unit ``progress + 1``; with every
  unit marked in order it is the first unmarked one.

Entries without any counted unit row fall back to the announced ``unit_count``: ``behind`` is
``unit_count - progress`` and there is no ``next_unit`` (the client uses ``progress + 1``).
When even the count is unknown the entry stays listed with ``behind = 0``. A manga's stored
latest chapter number (``Media.latest_chapter``) raises the released total of both cases to at
least its whole part, exactly as :func:`lumtracker.library.released.compute_units_out` does.

The whole section costs a fixed number of queries whatever the number of entries.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Integer, Select, and_, case, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from lumtracker.calendar import service as calendar_service
from lumtracker.library.released import (
    PROGRESS_KIND,
    UnitRows,
    compute_units_out,
    latest_chapter_of,
    whole_chapters,
)
from lumtracker.models import (
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaType,
    MediaUnit,
    ReleaseStatus,
    UnitProgress,
)
from lumtracker.models.types import utcnow
from lumtracker.modules import MediaScope, in_scope

#: Days ahead covered by the "coming up" section.
UPCOMING_DAYS = 7
#: Statuses whose releases are listed in "coming up": everything but dropped.
UPCOMING_STATUSES = tuple(s for s in LibraryStatus if s is not LibraryStatus.DROPPED)


@dataclass(frozen=True, slots=True)
class NextUnit:
    unit_id: int
    kind: str
    season_number: int
    number: float
    title: str | None
    released_at: datetime | None


@dataclass(frozen=True, slots=True)
class ContinueRow:
    entry: LibraryEntry
    next_unit: NextUnit | None
    #: Value ``progress`` takes after consuming the next unit (what the +1 button sends).
    next_progress: int
    behind: int


@dataclass(frozen=True, slots=True)
class _Stats:
    total: int
    out: int
    marked: int
    marked_out: int


def _counted() -> ColumnElement[bool]:
    """SQL condition: ``MediaUnit`` rows that count towards progress (see the module doc)."""
    kind = case(
        *[(Media.media_type == t, k) for t, k in PROGRESS_KIND.items()],
        else_=None,
    )
    other = aliased(MediaUnit)
    has_real_season = exists().where(
        other.media_id == MediaUnit.media_id,
        other.kind == MediaUnit.kind,
        other.season_number > 0,
        cast(other.number, Integer) == other.number,
    )
    return and_(
        MediaUnit.kind == kind,
        cast(MediaUnit.number, Integer) == MediaUnit.number,
        or_(MediaUnit.season_number > 0, ~has_real_season),
    )


def _is_out(now: datetime) -> ColumnElement[bool]:
    return or_(MediaUnit.released_at.is_(None), MediaUnit.released_at <= now)


def _entry_units(user_id: int) -> Select[Any]:
    """``FROM`` clause: the user's current entries joined to their counted units' progress."""
    return (
        select(LibraryEntry.id)
        .select_from(LibraryEntry)
        .join(Media, Media.id == LibraryEntry.media_id)
        .join(MediaUnit, MediaUnit.media_id == LibraryEntry.media_id)
        .outerjoin(
            UnitProgress,
            (UnitProgress.entry_id == LibraryEntry.id) & (UnitProgress.unit_id == MediaUnit.id),
        )
        .where(
            LibraryEntry.user_id == user_id,
            LibraryEntry.status == LibraryStatus.CURRENT,
            _counted(),
        )
    )


def _stats_select(user_id: int, now: datetime) -> Select[int, int, Any, Any, Any]:
    out = _is_out(now)
    marked = UnitProgress.unit_id.is_not(None)

    def count_if(cond: ColumnElement[bool]) -> ColumnElement[Any]:
        return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)

    return (
        _entry_units(user_id)
        .with_only_columns(
            LibraryEntry.id.label("entry_id"),
            func.count(MediaUnit.id).label("total"),
            count_if(out).label("out"),
            count_if(marked).label("marked"),
            count_if(out & marked).label("marked_out"),
        )
        .group_by(LibraryEntry.id)
    )


async def _unit_stats(session: AsyncSession, user_id: int, now: datetime) -> dict[int, _Stats]:
    rows = await session.execute(_stats_select(user_id, now))
    return {r.entry_id: _Stats(r.total, int(r.out), int(r.marked), int(r.marked_out)) for r in rows}


async def _next_units(
    session: AsyncSession, user_id: int, entry_ids: list[int], now: datetime
) -> dict[int, NextUnit]:
    """The next unit of each entry in one query (see the module doc for the rule)."""
    if not entry_ids:
        return {}
    stats = _stats_select(user_id, now).where(LibraryEntry.id.in_(entry_ids)).cte("stats")
    counter_only = case(
        (LibraryEntry.progress > stats.c.marked, LibraryEntry.progress - stats.c.marked), else_=0
    )
    ranked = (
        _entry_units(user_id)
        .join(stats, stats.c.entry_id == LibraryEntry.id)
        .with_only_columns(
            LibraryEntry.id.label("entry_id"),
            MediaUnit.id.label("unit_id"),
            MediaUnit.kind,
            MediaUnit.season_number,
            MediaUnit.number,
            MediaUnit.title,
            MediaUnit.released_at,
            (counter_only + 1).label("wanted"),
            func.row_number()
            .over(
                partition_by=LibraryEntry.id,
                order_by=(MediaUnit.season_number, MediaUnit.number, MediaUnit.id),
            )
            .label("rn"),
        )
        .where(_is_out(now), UnitProgress.unit_id.is_(None))
        .subquery("ranked")
    )
    rows = await session.execute(select(ranked).where(ranked.c.rn == ranked.c.wanted))
    return {
        r.entry_id: NextUnit(
            unit_id=r.unit_id,
            kind=r.kind,
            season_number=r.season_number,
            number=r.number,
            title=r.title,
            released_at=r.released_at,
        )
        for r in rows
    }


def _fallback_behind(entry: LibraryEntry) -> int | None:
    """Units left according to the announced count only (``None`` when it is unknown)."""
    media = entry.media
    if media.media_type is MediaType.MOVIE:
        return 0 if entry.progress >= 1 else 1
    out = compute_units_out(
        media.release_status, media.unit_count, UnitRows(0, 0), latest_chapter_of(media)
    )
    return None if out is None else max(0, out - entry.progress)


async def continue_watching(
    session: AsyncSession,
    user_id: int,
    limit: int,
    *,
    now: datetime | None = None,
    scope: MediaScope = None,
) -> list[ContinueRow]:
    """Current entries with something released left to consume, most recently progressed first.

    ``limit`` applies per media type, so a long manga backlog cannot push anime out of the list.
    ``scope`` (a module's media types) leaves out entries of other types.
    """
    now = now or utcnow()
    entries = (
        (
            await session.scalars(
                select(LibraryEntry)
                .join(Media, Media.id == LibraryEntry.media_id)
                .where(
                    LibraryEntry.user_id == user_id,
                    LibraryEntry.status == LibraryStatus.CURRENT,
                    in_scope(Media.media_type, scope),
                )
                .order_by(LibraryEntry.updated_at.desc(), LibraryEntry.id.desc())
            )
        )
        .unique()
        .all()
    )
    if not entries:
        return []
    stats = await _unit_stats(session, user_id, now)
    chosen: list[tuple[LibraryEntry, int, bool]] = []  # entry, behind, has unit rows
    per_type: dict[MediaType, int] = {}
    for entry in entries:
        if per_type.get(entry.media.media_type, 0) >= limit:
            continue
        s = stats.get(entry.id)
        if s is None:
            left = _fallback_behind(entry)
            if left is None or left > 0:  # unknown total: still worth continuing
                chosen.append((entry, left or 0, False))
                per_type[entry.media.media_type] = per_type.get(entry.media.media_type, 0) + 1
            continue
        done = s.marked_out + max(0, entry.progress - s.marked)
        out = s.out
        latest = whole_chapters(latest_chapter_of(entry.media))
        if latest is not None and entry.media.release_status is not ReleaseStatus.FINISHED:
            out = max(out, latest)  # the highest chapter number seen, see library/released.py
        if out - done > 0:
            chosen.append((entry, out - done, True))
            per_type[entry.media.media_type] = per_type.get(entry.media.media_type, 0) + 1
    nexts = await _next_units(session, user_id, [e.id for e, _, rows in chosen if rows], now)
    return [
        ContinueRow(
            entry=entry,
            next_unit=nexts.get(entry.id),
            next_progress=entry.progress + 1,
            behind=behind,
        )
        for entry, behind, _ in chosen
    ]


async def planned(
    session: AsyncSession, user_id: int, limit: int, scope: MediaScope = None
) -> list[LibraryEntry]:
    """The first planned entries, in the order they were added."""
    rows = await session.scalars(
        select(LibraryEntry)
        .join(Media, Media.id == LibraryEntry.media_id)
        .where(
            LibraryEntry.user_id == user_id,
            LibraryEntry.status == LibraryStatus.PLANNING,
            in_scope(Media.media_type, scope),
        )
        .order_by(LibraryEntry.created_at, LibraryEntry.id)
        .limit(limit)
    )
    return list(rows.unique().all())


async def entry_total(session: AsyncSession, user_id: int, scope: MediaScope = None) -> int:
    """How many entries the user has (0 means a brand-new library); ``scope`` narrows the count."""
    return int(
        await session.scalar(
            select(func.count())
            .select_from(LibraryEntry)
            .join(Media, Media.id == LibraryEntry.media_id)
            .where(LibraryEntry.user_id == user_id, in_scope(Media.media_type, scope))
        )
        or 0
    )


async def upcoming(
    session: AsyncSession,
    user_id: int,
    limit: int,
    *,
    now: datetime | None = None,
    scope: MediaScope = None,
) -> list[calendar_service.CalendarRow]:
    """Releases in the next :data:`UPCOMING_DAYS` days for everything the user still tracks.

    Every status except *dropped* counts (planning, current, paused, completed, repeating):
    a planned show premiering or a finished one's new season is still worth seeing coming.
    """
    now = now or utcnow()
    rows = await calendar_service.releases_between(
        session,
        user_id,
        now,
        now + timedelta(days=UPCOMING_DAYS),
        statuses=UPCOMING_STATUSES,
        scope=scope,
    )
    return rows[:limit]
