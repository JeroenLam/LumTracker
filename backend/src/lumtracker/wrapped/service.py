"""Recording and reading monthly activity (``activity_month``); framework-free, callers commit.

Every month is a UTC calendar month. Recording is an upsert that adds to the stored count;
callers decide what a change is worth (see ``docs/wrapped.md``, "What counts").
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import ActivityCategory, ActivityMonth, MediaType, UnitKind
from lumtracker.models.types import utcnow

#: Months in a year, the length of every ``months`` array.
MONTHS = 12


def month_of(when: datetime) -> str:
    """The ``YYYY-MM`` UTC month of an aware datetime."""
    return when.astimezone(UTC).strftime("%Y-%m")


def current_month() -> str:
    """The ``YYYY-MM`` UTC month of now."""
    return month_of(utcnow())


def unit_category(media_type: MediaType, kind: UnitKind) -> ActivityCategory | None:
    """The category a newly consumed unit counts in, or ``None`` when units of it are not counted.

    Episodes count for anime and series, chapters for manga, movies for films. Volumes and
    pages are not counted here (books count their page counter, see :func:`counter_category`).
    """
    if kind is UnitKind.EPISODE and media_type in (MediaType.ANIME, MediaType.SERIES):
        return ActivityCategory(media_type.value)
    if kind is UnitKind.CHAPTER and media_type is MediaType.MANGA:
        return ActivityCategory.MANGA
    if kind is UnitKind.MOVIE and media_type is MediaType.MOVIE:
        return ActivityCategory.MOVIE
    return None


def counter_category(media_type: MediaType) -> ActivityCategory:
    """The category of a rise in a library entry's progress counter (episodes, chapters,
    movies or book pages, by media type)."""
    return ActivityCategory(media_type.value)


async def record(
    session: AsyncSession,
    user_id: int,
    category: ActivityCategory,
    count: int,
    when: datetime | None = None,
) -> None:
    """Add ``count`` to the user's ``category`` in the month of ``when`` (default: now, UTC).

    Does nothing for a zero or negative count. Does not commit.
    """
    if count <= 0:
        return
    month = month_of(when) if when is not None else current_month()
    stmt = sqlite_insert(ActivityMonth).values(
        user_id=user_id, month=month, category=category, count=count
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[ActivityMonth.user_id, ActivityMonth.month, ActivityMonth.category],
        set_={"count": ActivityMonth.count + stmt.excluded.count},
    )
    await session.execute(stmt)


@dataclass(slots=True)
class CategoryYear:
    """One category over one year: the total and the count of each month, January first."""

    category: ActivityCategory
    total: int
    months: list[int]
    #: The month (1-12) with the most activity (the earliest on a tie); ``None`` when empty.
    busiest_month: int | None


@dataclass(slots=True)
class WrappedYear:
    """The Wrapped summary of one year."""

    year: int
    #: Years that have any activity, newest first.
    years: list[int]
    #: One entry per category, in :class:`ActivityCategory` order, zeros included.
    categories: list[CategoryYear]


async def wrapped_year(session: AsyncSession, user_id: int, year: int) -> WrappedYear:
    """The year's counts per category plus the years the user has activity in."""
    rows = await session.execute(
        select(ActivityMonth.category, ActivityMonth.month, ActivityMonth.count).where(
            ActivityMonth.user_id == user_id,
            ActivityMonth.month.like(f"{year:04d}-%"),
        )
    )
    by_category: dict[ActivityCategory, list[int]] = {
        category: [0] * MONTHS for category in ActivityCategory
    }
    for category, month, count in rows:
        by_category[category][int(month[5:7]) - 1] += count
    categories = [
        CategoryYear(
            category=category,
            total=sum(months),
            months=months,
            busiest_month=_busiest(months),
        )
        for category, months in by_category.items()
    ]
    return WrappedYear(
        year=year,
        years=await active_years(session, user_id),
        categories=categories,
    )


def _busiest(months: list[int]) -> int | None:
    if not any(months):
        return None
    best = max(range(MONTHS), key=lambda i: (months[i], -i))
    return best + 1


async def active_years(session: AsyncSession, user_id: int) -> list[int]:
    """Years with any recorded activity, newest first."""
    year_expr = func.substr(ActivityMonth.month, 1, 4)
    rows = await session.scalars(
        select(year_expr)
        .where(ActivityMonth.user_id == user_id, ActivityMonth.count > 0)
        .distinct()
        .order_by(year_expr.desc())
    )
    return [int(y) for y in rows]
