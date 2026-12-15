"""Statistics computed from one user's library (see ``docs/stats.md`` for the rules).

Consumption is derived per library entry:

* if the entry has per-unit progress rows, every row whose ``completed_at`` falls in the
  period is one consumed unit (runtime: the unit's own duration, else the media's default);
* otherwise the entry's ``progress`` counter is used as a lump sum, dated by ``completed_on``.
  With no year filter it always counts; with a year filter it counts only when ``completed_on``
  is in that year.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import (
    CreditRole,
    LibraryEntry,
    LibraryStatus,
    MediaType,
    UnitKind,
    UnitProgress,
)
from lumtracker.models.media import MediaUnit
from lumtracker.modules import MediaScope
from lumtracker.titles import DEFAULT_TITLE_LANGUAGE, TitleLanguage, display_title

TOP_N = 10
SCORE_BUCKETS = 10


class StatsError(Exception):
    """A request the stats cannot answer."""


@dataclass(frozen=True, slots=True)
class Count:
    key: str
    count: int


@dataclass(frozen=True, slots=True)
class ActivityPoint:
    period: str  # "YYYY-MM" for a year view, "YYYY" for all time
    units: int
    minutes: int


@dataclass(frozen=True, slots=True)
class Totals:
    entries: int
    episodes_watched: int
    chapters_read: int
    pages_read: int
    minutes_watched: int
    mean_score: float | None  # 0-100 scale
    books_finished: int


@dataclass(frozen=True, slots=True)
class TopRated:
    media_id: int
    title: str
    score: int


@dataclass(frozen=True, slots=True)
class BookActivity:
    period: str  # "YYYY-MM" for a year view, "YYYY" for all time
    finished: int
    pages: int


@dataclass(frozen=True, slots=True)
class BookRef:
    """A finished book with a known page count (longest / shortest)."""

    media_id: int
    title: str
    pages: int


@dataclass(frozen=True, slots=True)
class ReadingBook:
    media_id: int
    title: str
    progress: int  # current page
    pages: int | None  # page count, unknown for some books
    pages_left: int | None


@dataclass(frozen=True, slots=True)
class Books:
    """Book figures (media type ``book``), see ``docs/stats.md``."""

    activity: list[BookActivity]
    rating_distribution: list[Count]  # ten buckets, finished and scored books
    mean_rating: float | None  # 0-100 scale
    longest: BookRef | None
    shortest: BookRef | None
    average_pages: float | None
    top_authors: list[Count]
    top_genres: list[Count]
    reading_count: int  # books currently reading (status current or repeating)
    currently_reading: list[ReadingBook]  # most recently updated first, at most TOP_N


@dataclass(frozen=True, slots=True)
class BookRecap:
    finished: int
    top_genre: str | None
    highest_rated: TopRated | None
    busiest_month: str | None  # "YYYY-MM" with the most pages read


@dataclass(frozen=True, slots=True)
class Recap:
    completed_titles: int
    top_genre: str | None
    highest_rated: TopRated | None
    busiest_month: str | None  # "YYYY-MM" with the most consumed units
    books: BookRecap


@dataclass(frozen=True, slots=True)
class CategoryStats:
    """Summary of one media type (always computed over all types, ignoring the type filter)."""

    media_type: str
    entries: int
    units: int  # episodes + films + chapters + pages consumed
    minutes: int
    mean_score: float | None  # 0-100 scale


@dataclass(frozen=True, slots=True)
class Stats:
    year: int | None
    media_type: str | None
    categories: list[CategoryStats]
    available_years: list[int]
    totals: Totals
    activity: list[ActivityPoint]
    statuses: list[Count]
    media_types: list[Count]
    genres: list[Count]
    scores: list[Count]
    studios: list[Count]
    authors: list[Count]
    books: Books
    recap: Recap | None


@dataclass(slots=True)
class _Event:
    """Units consumed on one day for one entry (or a lump sum when ``day`` is unknown)."""

    entry_id: int
    day: date | None
    kind_counts: Counter[UnitKind] = field(default_factory=Counter)
    minutes: int = 0


#: The unit an entry's bare ``progress`` counter counts, where it is not an episode.
_ENTRY_UNIT_KIND = {MediaType.MANGA: UnitKind.CHAPTER, MediaType.BOOK: UnitKind.PAGE}


def _in_year(day: date | None, year: int | None) -> bool:
    return year is None or (day is not None and day.year == year)


def _top(counter: Counter[str]) -> list[Count]:
    ranked = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0].lower()))
    return [Count(k, n) for k, n in ranked[:TOP_N]]


def score_bucket(score: int) -> int:
    """1-10 bucket for a 0-100 score (0-10 -> 1, 11-20 -> 2, ... 91-100 -> 10)."""
    return max(1, -(-score // 10))


async def compute(
    session: AsyncSession,
    user_id: int,
    year: int | None,
    language: TitleLanguage = DEFAULT_TITLE_LANGUAGE,
    media_type: MediaType | None = None,
    scope: MediaScope = None,
) -> Stats:
    """Compute the stats of ``user_id``, optionally limited to calendar ``year`` (UTC).

    ``media_type`` scopes every figure to that type, except ``categories`` which always
    covers all types (so the type picker keeps its tabs).

    ``scope`` (a module's media types) is applied first and narrows everything, ``categories``
    and the ``media_types`` counts included, to those types; a ``media_type`` outside it leaves
    an empty result.

    Titles in the result (the recap's highest rated work) follow ``language``; which work wins
    ties is decided by the stored title, so the choice never changes the numbers.
    """
    result = await session.scalars(select(LibraryEntry).where(LibraryEntry.user_id == user_id))
    entries = [e for e in result.unique() if scope is None or e.media.media_type in scope]
    kept_ids = {e.id for e in entries}
    rows = (
        await session.execute(
            select(UnitProgress, MediaUnit.kind, MediaUnit.duration_minutes)
            .join(MediaUnit, MediaUnit.id == UnitProgress.unit_id)
            .join(LibraryEntry, LibraryEntry.id == UnitProgress.entry_id)
            .where(LibraryEntry.user_id == user_id)
        )
    ).all()
    rows = [r for r in rows if r[0].entry_id in kept_ids]
    by_id = {e.id: e for e in entries}

    years: dict[int, set[int]] = {}  # entry id -> years with activity
    with_units: set[int] = set()
    # (entry, day) -> event, for per-unit rows in the period
    events: dict[tuple[int, date | None], _Event] = {}
    active: set[int] = set()  # entries touched in the period
    for prog, kind, duration in rows:
        entry = by_id[prog.entry_id]
        with_units.add(entry.id)
        day = prog.completed_at.date()
        years.setdefault(entry.id, set()).add(day.year)
        if not _in_year(day, year):
            continue
        active.add(entry.id)
        ev = events.setdefault((entry.id, day), _Event(entry.id, day))
        ev.kind_counts[kind] += 1
        ev.minutes += duration or entry.media.unit_duration_minutes or 0

    for e in entries:
        years.setdefault(e.id, set()).update(d.year for d in (e.started_on, e.completed_on) if d)
        if year is not None and (_in_year(e.started_on, year) or _in_year(e.completed_on, year)):
            active.add(e.id)
        if e.id in with_units or e.progress <= 0 or not _in_year(e.completed_on, year):
            continue
        kind = _ENTRY_UNIT_KIND.get(e.media.media_type, UnitKind.EPISODE)
        ev = events.setdefault((e.id, e.completed_on), _Event(e.id, e.completed_on))
        ev.kind_counts[kind] += e.progress
        ev.minutes += e.progress * (e.media.unit_duration_minutes or 0)

    scoped = entries if year is None else [e for e in entries if e.id in active]

    def consumption(ids: set[int] | None) -> tuple[int, int, int, int, int]:
        """(chapters, episodes, minutes, units, pages) of the events of ``ids`` (all if None)."""
        ch = ep = pg = mins = 0
        for ev in events.values():
            if ids is not None and ev.entry_id not in ids:
                continue
            ch += ev.kind_counts[UnitKind.CHAPTER]
            pg += ev.kind_counts[UnitKind.PAGE]
            ep += ev.kind_counts[UnitKind.EPISODE] + ev.kind_counts[UnitKind.MOVIE]
            mins += ev.minutes
        return ch, ep, mins, ch + ep + pg, pg

    def mean_of(items: list[LibraryEntry]) -> float | None:
        vals = [e.score for e in items if e.score is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    categories = []
    shown_types: Iterable[MediaType] = MediaType if scope is None else scope
    for t in shown_types:
        members = [e for e in scoped if e.media.media_type == t]
        _, _, mins, units, _ = consumption({e.id for e in members})
        categories.append(CategoryStats(t.value, len(members), units, mins, mean_of(members)))

    if media_type is not None:
        scoped = [e for e in scoped if e.media.media_type == media_type]
        entries = [e for e in entries if e.media.media_type == media_type]
        kept = {e.id for e in entries}
        events = {k: v for k, v in events.items() if v.entry_id in kept}
        years = {k: v for k, v in years.items() if k in kept}

    chapters, episodes, minutes, _, pages = consumption(None)
    activity: Counter[str] = Counter()
    activity_min: Counter[str] = Counter()
    for ev in events.values():
        n_total = sum(ev.kind_counts.values())
        if ev.day is not None:
            label = ev.day.strftime("%Y-%m" if year is not None else "%Y")
            activity[label] += n_total
            activity_min[label] += ev.minutes
    points = [ActivityPoint(p, activity[p], activity_min[p]) for p in sorted(activity)]
    if year is not None:
        by_month = {p.period: p for p in points}
        points = [
            by_month.get(f"{year}-{m:02d}") or ActivityPoint(f"{year}-{m:02d}", 0, 0)
            for m in range(1, 13)
        ]

    scored = [e for e in scoped if e.score is not None]
    genres: Counter[str] = Counter()
    studios: Counter[str] = Counter()
    authors: Counter[str] = Counter()
    types: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    for e in scoped:
        statuses[e.status.value] += 1
        types[e.media.media_type.value] += 1
        genres.update({g.name for g in e.media.genres})
        for c in e.media.credits:
            if c.role == CreditRole.STUDIO:
                studios[c.creator.name] += 1
            elif c.role == CreditRole.AUTHOR:
                authors[c.creator.name] += 1
    score_counts = Counter(score_bucket(e.score) for e in scored if e.score is not None)

    books, book_recap = _books(entries, scoped, events, year, language)
    recap = None
    if year is not None:
        best = max(scored, key=lambda e: (e.score or 0, e.media.title), default=None)
        busiest = max(points, key=lambda p: p.units, default=None)
        recap = Recap(
            completed_titles=sum(
                1
                for e in entries
                if e.status == LibraryStatus.COMPLETED and _in_year(e.completed_on, year)
            ),
            top_genre=_top(genres)[0].key if genres else None,
            highest_rated=(
                TopRated(
                    best.media_id,
                    display_title(best.media.titles, best.media.title, language),
                    best.score or 0,
                )
                if best
                else None
            ),
            busiest_month=busiest.period if busiest and busiest.units else None,
            books=book_recap,
        )

    mean = mean_of(scoped)
    return Stats(
        year=year,
        media_type=media_type.value if media_type else None,
        categories=categories,
        available_years=sorted({y for ys in years.values() for y in ys}, reverse=True),
        totals=Totals(
            len(scoped),
            episodes,
            chapters,
            pages,
            minutes,
            mean,
            books_finished=_finished_count(entries, year),
        ),
        activity=points,
        statuses=[Count(s.value, statuses[s.value]) for s in LibraryStatus],
        media_types=[Count(t.value, types[t.value]) for t in shown_types],
        genres=_top(genres),
        scores=[Count(str(b), score_counts[b]) for b in range(1, SCORE_BUCKETS + 1)],
        studios=_top(studios),
        authors=_top(authors),
        books=books,
        recap=recap,
    )


def _is_finished_book(entry: LibraryEntry, year: int | None) -> bool:
    """A book is finished when its status is completed and ``completed_on`` is in the period.

    With no year every completed book counts, dated or not (the all-time rule of the counters).
    """
    return (
        entry.media.media_type == MediaType.BOOK
        and entry.status == LibraryStatus.COMPLETED
        and _in_year(entry.completed_on, year)
    )


def _finished_count(entries: list[LibraryEntry], year: int | None) -> int:
    return sum(1 for e in entries if _is_finished_book(e, year))


def _books(
    entries: list[LibraryEntry],
    scoped: list[LibraryEntry],
    events: dict[tuple[int, date | None], _Event],
    year: int | None,
    language: TitleLanguage,
) -> tuple[Books, BookRecap]:
    """Book figures and the book recap. ``entries`` already carry the module and type filters,
    so a type other than book leaves them empty. Pages come from the consumption events (dated
    like the counters), finished books from the entries themselves."""
    finished = [e for e in entries if _is_finished_book(e, year)]

    def label(day: date) -> str:
        return day.strftime("%Y-%m" if year is not None else "%Y")

    finished_by: Counter[str] = Counter()
    pages_by: Counter[str] = Counter()
    for e in finished:
        if e.completed_on is not None:
            finished_by[label(e.completed_on)] += 1
    for ev in events.values():
        if ev.day is not None and ev.kind_counts[UnitKind.PAGE]:
            pages_by[label(ev.day)] += ev.kind_counts[UnitKind.PAGE]

    periods: list[str]
    if year is not None:
        periods = [f"{year}-{m:02d}" for m in range(1, 13)]
    else:
        seen = set(finished_by) | set(pages_by)
        periods = [str(y) for y in range(int(min(seen)), int(max(seen)) + 1)] if seen else []
    activity = [BookActivity(p, finished_by[p], pages_by[p]) for p in periods]

    rated = [e for e in finished if e.score is not None]
    rating_counts = Counter(score_bucket(e.score) for e in rated if e.score is not None)

    sized: list[tuple[int, LibraryEntry]] = []
    for e in finished:
        if e.media.unit_count is not None:
            sized.append((e.media.unit_count, e))

    def ref(item: tuple[int, LibraryEntry]) -> BookRef:
        pages, e = item
        return BookRef(e.media_id, display_title(e.media.titles, e.media.title, language), pages)

    # Ties: the stored title (case-sensitive, as the recap does), then the id.
    longest = min(sized, key=lambda p: (-p[0], p[1].media.title, p[1].media_id), default=None)
    shortest = min(sized, key=lambda p: (p[0], p[1].media.title, p[1].media_id), default=None)

    authors: Counter[str] = Counter()
    genres: Counter[str] = Counter()
    for e in finished:
        authors.update({c.creator.name for c in e.media.credits if c.role == CreditRole.AUTHOR})
        genres.update({g.name for g in e.media.genres})

    reading = [
        e
        for e in scoped
        if e.media.media_type == MediaType.BOOK
        and e.status in (LibraryStatus.CURRENT, LibraryStatus.REPEATING)
    ]
    reading.sort(key=lambda e: (e.updated_at, e.id), reverse=True)
    currently = [
        ReadingBook(
            e.media_id,
            display_title(e.media.titles, e.media.title, language),
            e.progress,
            e.media.unit_count,
            (max(0, e.media.unit_count - e.progress) if e.media.unit_count is not None else None),
        )
        for e in reading[:TOP_N]
    ]

    busiest = max(activity, key=lambda a: a.pages, default=None)
    best = max(rated, key=lambda e: (e.score or 0, e.media.title), default=None)
    recap = BookRecap(
        finished=len(finished),
        top_genre=_top(genres)[0].key if genres else None,
        highest_rated=(
            TopRated(
                best.media_id,
                display_title(best.media.titles, best.media.title, language),
                best.score or 0,
            )
            if best
            else None
        ),
        busiest_month=busiest.period if busiest and busiest.pages else None,
    )
    books = Books(
        activity=activity,
        rating_distribution=[Count(str(b), rating_counts[b]) for b in range(1, SCORE_BUCKETS + 1)],
        mean_rating=_mean(rated),
        longest=ref(longest) if longest else None,
        shortest=ref(shortest) if shortest else None,
        average_pages=round(sum(p for p, _ in sized) / len(sized), 1) if sized else None,
        top_authors=_top(authors),
        top_genres=_top(genres),
        reading_count=len(reading),
        currently_reading=currently,
    )
    return books, recap


def _mean(items: list[LibraryEntry]) -> float | None:
    vals = [e.score for e in items if e.score is not None]
    return round(sum(vals) / len(vals), 1) if vals else None
