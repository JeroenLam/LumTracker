"""Queries behind the release calendar and the new-units feed (all scoped to one user)."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import LibraryEntry, LibraryStatus, Media, MediaUnit, UnitKind, UnitProgress
from lumtracker.modules import MediaScope, in_scope

MAX_RANGE_DAYS = 62


class CalendarError(Exception):
    """A request the calendar cannot answer (bad range)."""


@dataclass(frozen=True, slots=True)
class CalendarRow:
    unit: MediaUnit
    media: Media
    consumed: bool


@dataclass(frozen=True, slots=True)
class FeedGroup:
    media: Media
    kind: UnitKind
    count: int
    first_number: float
    last_number: float
    announced_at: datetime  # newest announcement within the group


@dataclass(frozen=True, slots=True)
class Feed:
    groups: list[FeedGroup]
    total_units: int
    latest: datetime | None


def as_utc(value: datetime) -> datetime:
    """Treat naive datetimes as UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def range_bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """Half-open UTC interval covering ``start`` through ``end`` inclusive."""
    if end < start:
        raise CalendarError("end must not be before start")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise CalendarError(f"range may span at most {MAX_RANGE_DAYS} days")
    return (
        datetime.combine(start, time.min, tzinfo=UTC),
        datetime.combine(end + timedelta(days=1), time.min, tzinfo=UTC),
    )


async def releases(
    session: AsyncSession, user_id: int, start: date, end: date, scope: MediaScope = None
) -> list[CalendarRow]:
    """Units with a ``released_at`` in the range for media in the user's library."""
    lo, hi = range_bounds(start, end)
    return await releases_between(session, user_id, lo, hi, scope=scope)


async def releases_between(
    session: AsyncSession,
    user_id: int,
    lo: datetime,
    hi: datetime,
    *,
    statuses: Collection[LibraryStatus] | None = None,
    scope: MediaScope = None,
) -> list[CalendarRow]:
    """Units released in ``[lo, hi)`` for media in the user's library (no span limit).

    ``statuses`` restricts the entries considered (default: every status); ``scope`` (a module's
    media types) leaves out media of other types.
    """
    stmt = (
        select(MediaUnit, Media, UnitProgress.unit_id.is_not(None))
        .join(Media, Media.id == MediaUnit.media_id)
        .join(LibraryEntry, (LibraryEntry.media_id == Media.id) & (LibraryEntry.user_id == user_id))
        .outerjoin(
            UnitProgress,
            (UnitProgress.entry_id == LibraryEntry.id) & (UnitProgress.unit_id == MediaUnit.id),
        )
        .where(
            MediaUnit.released_at >= lo,
            MediaUnit.released_at < hi,
            in_scope(Media.media_type, scope),
        )
        .order_by(MediaUnit.released_at, Media.title, MediaUnit.season_number, MediaUnit.number)
    )
    if statuses is not None:
        stmt = stmt.where(LibraryEntry.status.in_(statuses))
    return [CalendarRow(u, m, bool(c)) for u, m, c in (await session.execute(stmt)).all()]


async def new_units(
    session: AsyncSession, user_id: int, since: datetime, limit: int, scope: MediaScope = None
) -> Feed:
    """Units announced after ``since`` that appeared after the user began tracking the media.

    Back catalogue (stamped as announced when an item is first imported or later added) is
    excluded by the same ``first_seen_at`` rule the scheduler uses for events.
    """
    stmt = (
        select(MediaUnit, Media)
        .join(Media, Media.id == MediaUnit.media_id)
        .join(LibraryEntry, (LibraryEntry.media_id == Media.id) & (LibraryEntry.user_id == user_id))
        .where(
            MediaUnit.announced_at > as_utc(since),
            MediaUnit.first_seen_at >= LibraryEntry.created_at,
            in_scope(Media.media_type, scope),
        )
        .order_by(MediaUnit.announced_at.desc(), MediaUnit.number)
    )
    rows = (await session.execute(stmt)).all()
    groups: dict[tuple[int, UnitKind], list[MediaUnit]] = {}
    medias: dict[int, Media] = {}
    for unit, media in rows:
        groups.setdefault((media.id, unit.kind), []).append(unit)
        medias[media.id] = media
    out: list[FeedGroup] = []
    for (media_id, kind), units in groups.items():  # insertion order = newest group first
        numbers = [u.number for u in units]
        out.append(
            FeedGroup(
                media=medias[media_id],
                kind=kind,
                count=len(units),
                first_number=min(numbers),
                last_number=max(numbers),
                announced_at=max(as_utc(u.announced_at) for u in units if u.announced_at),
            )
        )
    latest = max((g.announced_at for g in out), default=None)
    return Feed(groups=out[:limit], total_units=len(rows), latest=latest)
