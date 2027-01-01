"""Library business logic (framework-free; callers commit).

Rules for keeping status and progress coherent when a user edits an entry. Values the user
sets *explicitly in the same request* always win over the automatic adjustments below.

* Moving to ``completed`` fills progress up to the units that are out now (see
  :mod:`lumtracker.library.released`) and sets ``completed_on``.
* Moving to ``current`` (or first progress while ``planning``) sets ``started_on``.
* Reaching the final unit while ``current`` completes the entry.
* Progress can never exceed a known unit count.
* :func:`reopen_completed` (run by the scheduler) moves a ``completed`` entry back to
  ``current`` when more units come out than it has consumed. ``completed_on`` is kept, as
  when a user moves an entry back by hand; it is overwritten on the next completion.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import ColumnElement, Select, case, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.library.released import (
    compute_units_out,
    latest_chapter_of,
    unit_rows_for,
    units_out_for,
)
from lumtracker.media_seasons import resolve_season_name, season_names_for
from lumtracker.models import (
    ActivityCategory,
    Genre,
    LibraryEntry,
    LibrarySeasonScore,
    LibraryStatus,
    Media,
    MediaTitle,
    MediaType,
    MediaUnit,
    ProgressSource,
    ReleaseStatus,
    UnitKind,
    UnitProgress,
)
from lumtracker.models.types import utcnow
from lumtracker.modules import MediaScope, in_scope, narrow
from lumtracker.titles import TitleLanguage, fallback_kinds
from lumtracker.wrapped import service as activity

#: Unit kinds counted by ``LibraryEntry.progress`` (volumes have their own counter).
PROGRESS_KINDS = (UnitKind.EPISODE, UnitKind.CHAPTER, UnitKind.MOVIE)


class LibraryError(Exception):
    """A rule violation; ``code`` lets the HTTP layer pick a status."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class SortKey(StrEnum):
    """Orderings offered by the list endpoint."""

    TITLE = "title"
    UPDATED = "updated"
    ADDED = "added"
    SCORE = "score"
    PROGRESS = "progress"


@dataclass(slots=True)
class LibraryFilter:
    """Criteria for listing a user's library."""

    #: Restrict to these media types (a ``type`` and/or ``module``, see ``modules.narrow``);
    #: ``()`` matches nothing.
    media_types: MediaScope = None
    status: LibraryStatus | None = None
    genre: str | None = None
    query: str | None = None
    sort: SortKey = SortKey.UPDATED
    descending: bool = True
    #: ``None`` returns every match (used when grouping by franchise).
    limit: int | None = 50
    offset: int = 0
    #: The user's title language: ``sort=title`` orders by the title shown in that language.
    title_language: TitleLanguage = TitleLanguage.DEFAULT
    #: Leave out completed entries. Ignored when ``status`` is set (an explicit status wins).
    hide_completed: bool = False


def _today() -> date:
    return datetime.now(UTC).date()


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _filtered(user_id: int, f: LibraryFilter) -> Select[Any]:
    stmt = (
        select(LibraryEntry)
        .join(Media, Media.id == LibraryEntry.media_id)
        .where(LibraryEntry.user_id == user_id)
    )
    if f.media_types is not None:
        stmt = stmt.where(in_scope(Media.media_type, f.media_types))
    if f.status is not None:
        stmt = stmt.where(LibraryEntry.status == f.status)
    elif f.hide_completed:
        stmt = stmt.where(LibraryEntry.status != LibraryStatus.COMPLETED)
    if f.genre:
        stmt = stmt.where(Media.genres.any(func.lower(Genre.name) == f.genre.lower()))
    if f.query and f.query.strip():
        like = f"%{_escape_like(f.query.strip().lower())}%"
        stmt = stmt.where(
            or_(
                func.lower(Media.title).like(like, escape="\\"),
                Media.titles.any(func.lower(MediaTitle.title).like(like, escape="\\")),
            )
        )
    return stmt


def displayed_title_expr(language: TitleLanguage) -> Any:
    """SQL for the title :func:`lumtracker.titles.display_title` returns, per ``Media`` row.

    One correlated scalar subquery per title kind in the fallback chain, wrapped in
    ``coalesce`` ending in the stored title. Blank titles are skipped like in Python. Sorting
    in SQL (instead of in Python for one page) keeps ``LIMIT``/``OFFSET`` pagination exact.
    """
    candidates: list[ColumnElement[str]] = [
        select(func.trim(MediaTitle.title))
        .where(
            MediaTitle.media_id == Media.id,
            MediaTitle.kind == kind,
            func.trim(MediaTitle.title) != "",
        )
        .order_by(MediaTitle.id)
        .limit(1)
        .correlate(Media)
        .scalar_subquery()
        for kind in fallback_kinds(language)
    ]
    return func.coalesce(*candidates, Media.title) if candidates else Media.title


def _sort_columns(language: TitleLanguage) -> dict[SortKey, Any]:
    return {
        SortKey.TITLE: func.lower(displayed_title_expr(language)),
        SortKey.UPDATED: LibraryEntry.updated_at,
        SortKey.ADDED: LibraryEntry.created_at,
        SortKey.SCORE: LibraryEntry.score,
        SortKey.PROGRESS: LibraryEntry.progress,
    }


async def list_entries(
    session: AsyncSession, user_id: int, f: LibraryFilter
) -> tuple[Sequence[LibraryEntry], int]:
    """A page of entries plus the total number matching the filter."""
    base = _filtered(user_id, f)
    total = await session.scalar(select(func.count()).select_from(base.subquery()))
    column = _sort_columns(f.title_language)[f.sort]
    primary = column.desc() if f.descending else column.asc()
    # Unscored items always sort last; the id makes pagination deterministic.
    ordering = [primary.nulls_last(), LibraryEntry.id.asc()]
    stmt = base.order_by(*ordering)
    if f.limit is not None:
        stmt = stmt.limit(f.limit).offset(f.offset)
    rows = await session.scalars(stmt)
    return rows.unique().all(), total or 0


async def get_entry(session: AsyncSession, user_id: int, entry_id: int) -> LibraryEntry | None:
    """An entry, only if it belongs to ``user_id``."""
    return await session.scalar(
        select(LibraryEntry).where(LibraryEntry.id == entry_id, LibraryEntry.user_id == user_id)
    )


async def add_entry(
    session: AsyncSession, user_id: int, media_id: int, fields: dict[str, Any]
) -> LibraryEntry:
    """Add a media item to the library."""
    media = await session.get(Media, media_id)
    if media is None:
        raise LibraryError("media_not_found", f"Media {media_id} does not exist")
    existing = await session.scalar(
        select(LibraryEntry.id).where(
            LibraryEntry.user_id == user_id, LibraryEntry.media_id == media_id
        )
    )
    if existing is not None:
        raise LibraryError("already_in_library", "This item is already in your library")
    entry = LibraryEntry(user_id=user_id, media_id=media_id, media=media)
    entry.unit_progress = []
    out = (await units_out_for(session, [media]))[media.id]
    apply_changes(entry, media, fields, creating=True, units_out=out)
    session.add(entry)
    await session.flush()
    await sync_single_unit(session, entry)
    await record_counter_gain(session, entry, previous=0)
    return entry


async def update_entry(
    session: AsyncSession,
    entry: LibraryEntry,
    fields: dict[str, Any],
    *,
    units_out: int | None = None,
) -> None:
    """The user's edit of an entry: apply ``fields``, keep the unit list in step, and record
    any rise in the progress counter as activity (``docs/wrapped.md``)."""
    previous = entry.progress
    apply_changes(entry, entry.media, fields, units_out=units_out)
    await sync_single_unit(session, entry)
    await record_counter_gain(session, entry, previous=previous)


async def record_counter_gain(session: AsyncSession, entry: LibraryEntry, *, previous: int) -> None:
    """Record ``entry.progress - previous`` (only a rise counts) in the media's category."""
    await activity.record(
        session,
        entry.user_id,
        activity.counter_category(entry.media.media_type),
        entry.progress - previous,
    )


async def sync_single_unit(session: AsyncSession, entry: LibraryEntry) -> None:
    """Keep a film's one unit in step with the entry's counter.

    A movie is a single unit, so "progress 1" (set directly, by completing the entry or on
    creation) must also mark that unit, otherwise the unit list would show it unwatched.
    Other media only record per-unit progress when units are marked explicitly.
    """
    if entry.media.media_type is not MediaType.MOVIE:
        return
    unit_ids = list(
        await session.scalars(
            select(MediaUnit.id).where(
                MediaUnit.media_id == entry.media_id, MediaUnit.kind == UnitKind.MOVIE
            )
        )
    )
    have = set(
        await session.scalars(select(UnitProgress.unit_id).where(UnitProgress.entry_id == entry.id))
    )
    if entry.progress >= 1:
        for unit_id in unit_ids:
            if unit_id not in have:
                session.add(UnitProgress(entry_id=entry.id, unit_id=unit_id))
    elif have:
        await session.execute(
            delete(UnitProgress).where(
                UnitProgress.entry_id == entry.id, UnitProgress.unit_id.in_(unit_ids)
            )
        )
    await session.flush()


def apply_changes(
    entry: LibraryEntry,
    media: Media,
    fields: dict[str, Any],
    *,
    creating: bool = False,
    units_out: int | None = None,
) -> None:
    """Apply user-supplied ``fields`` (only those present) with the coherence rules.

    ``units_out`` is the released-unit count (:func:`units_out_for`); completing an entry
    fills its progress up to it. It defaults to the announced ``unit_count``.
    """
    previous_status = None if creating else entry.status
    if creating:
        entry.status = LibraryStatus.PLANNING
        entry.progress = 0
        entry.repeat_count = 0
    for name, value in fields.items():
        if name == "progress" and value is None:
            continue
        setattr(entry, name, value)
    _validate(entry, media)

    explicit = fields.keys()
    status_changed = entry.status != previous_status
    today = _today()
    if (
        "progress" in explicit
        and "status" not in explicit
        and entry.progress > 0
        and entry.status == LibraryStatus.PLANNING
    ):
        entry.status = LibraryStatus.CURRENT
        status_changed = True
    if (
        "progress" in explicit
        and "status" not in explicit
        and media.unit_count
        and entry.progress >= media.unit_count
        and entry.status in (LibraryStatus.CURRENT, LibraryStatus.PLANNING, LibraryStatus.PAUSED)
    ):
        entry.status = LibraryStatus.COMPLETED
        status_changed = True

    if status_changed and entry.status == LibraryStatus.COMPLETED:
        fill = units_out if units_out is not None else media.unit_count
        if fill and entry.progress < fill and "progress" not in explicit:
            entry.progress = fill
        if "completed_on" not in explicit:
            entry.completed_on = today
        if entry.started_on is None and "started_on" not in explicit:
            entry.started_on = today
    if (
        status_changed
        and entry.status in (LibraryStatus.CURRENT, LibraryStatus.REPEATING)
        and entry.started_on is None
        and "started_on" not in explicit
    ):
        entry.started_on = today
    if entry.completed_on and entry.started_on and entry.completed_on < entry.started_on:
        raise LibraryError("invalid_dates", "completed_on cannot be before started_on")


def _validate(entry: LibraryEntry, media: Media) -> None:
    if entry.progress < 0:
        raise LibraryError("invalid_progress", "Progress cannot be negative")
    if media.unit_count is not None and entry.progress > media.unit_count:
        raise LibraryError(
            "invalid_progress", f"Progress cannot exceed the {media.unit_count} known units"
        )
    if entry.progress_volumes is not None:
        if entry.progress_volumes < 0:
            raise LibraryError("invalid_progress", "Volume progress cannot be negative")
        if media.volume_count is not None and entry.progress_volumes > media.volume_count:
            raise LibraryError(
                "invalid_progress",
                f"Volume progress cannot exceed the {media.volume_count} known volumes",
            )


async def delete_entry(session: AsyncSession, entry: LibraryEntry) -> None:
    """Remove an entry (its unit progress goes with it)."""
    await session.delete(entry)
    await session.flush()


async def mark_units(
    session: AsyncSession,
    entry: LibraryEntry,
    *,
    unit_ids: Sequence[int] | None,
    through_number: float | None,
    kind: UnitKind | None,
    completed: bool,
    source: ProgressSource = ProgressSource.MANUAL,
) -> int:
    """Mark units consumed (or not) and resync the entry's counters; returns units changed.

    Select units either by explicit ids or "everything up to and including
    ``through_number``" (optionally restricted to one ``kind``).
    """
    if (unit_ids is None) == (through_number is None):
        raise LibraryError("invalid_selection", "Provide exactly one of unit_ids or through_number")
    stmt = select(MediaUnit).where(MediaUnit.media_id == entry.media_id)
    if unit_ids is not None:
        stmt = stmt.where(MediaUnit.id.in_(set(unit_ids)))
    else:
        assert through_number is not None
        stmt = stmt.where(MediaUnit.number <= through_number)
        stmt = (
            stmt.where(MediaUnit.kind == kind)
            if kind
            else stmt.where(MediaUnit.kind.in_(PROGRESS_KINDS))
        )
    units = (await session.scalars(stmt)).all()
    if unit_ids is not None and len({u.id for u in units}) != len(set(unit_ids)):
        raise LibraryError("unit_not_found", "Some units do not belong to this media item")

    have = {
        row
        for row in await session.scalars(
            select(UnitProgress.unit_id).where(UnitProgress.entry_id == entry.id)
        )
    }
    changed = 0
    newly: Counter[ActivityCategory] = Counter()
    for unit in units:
        if completed and unit.id not in have:
            session.add(UnitProgress(entry_id=entry.id, unit_id=unit.id, source=source))
            changed += 1
            category = activity.unit_category(entry.media.media_type, unit.kind)
            if category is not None:
                newly[category] += 1
        elif not completed and unit.id in have:
            await session.execute(
                delete(UnitProgress).where(
                    UnitProgress.entry_id == entry.id, UnitProgress.unit_id == unit.id
                )
            )
            changed += 1
    await session.flush()
    # Counted here, not in resync_progress: the counter change it makes is the same activity.
    for category, n in newly.items():
        await activity.record(session, entry.user_id, category, n)
    await resync_progress(session, entry)
    return changed


async def resync_progress(session: AsyncSession, entry: LibraryEntry) -> None:
    """Recompute ``progress``/``progress_volumes`` from the per-unit records."""
    result = await session.execute(
        select(MediaUnit.kind, func.count())
        .join(UnitProgress, UnitProgress.unit_id == MediaUnit.id)
        .where(UnitProgress.entry_id == entry.id)
        .group_by(MediaUnit.kind)
    )
    counts = {kind: n for kind, n in result}
    media = entry.media
    fields: dict[str, Any] = {"progress": sum(counts.get(k, 0) for k in PROGRESS_KINDS)}
    if UnitKind.VOLUME in counts or entry.progress_volumes is not None:
        fields["progress_volumes"] = counts.get(UnitKind.VOLUME, 0)
    # Per-unit records may exceed the (possibly stale) advertised count: trust the units.
    if media.unit_count is not None and fields["progress"] > media.unit_count:
        fields["progress"] = media.unit_count
    out = (await units_out_for(session, [media]))[media.id]
    apply_changes(entry, media, fields, units_out=out)
    await session.flush()


async def unit_progress_ids(session: AsyncSession, entry: LibraryEntry) -> list[int]:
    """Ids of the units marked as consumed."""
    rows = await session.scalars(
        select(UnitProgress.unit_id)
        .where(UnitProgress.entry_id == entry.id)
        .order_by(UnitProgress.unit_id)
    )
    return list(rows)


async def season_scores(session: AsyncSession, entry: LibraryEntry) -> list[LibrarySeasonScore]:
    """The entry's per-season scores, by season number."""
    rows = await session.scalars(
        select(LibrarySeasonScore)
        .where(LibrarySeasonScore.entry_id == entry.id)
        .order_by(LibrarySeasonScore.season_number)
    )
    return list(rows)


async def set_season_score(
    session: AsyncSession, entry: LibraryEntry, season_number: int, score: int
) -> None:
    """Create or replace the score of one season (0-100); the season must have known units."""
    known = await session.scalar(
        select(MediaUnit.id)
        .where(MediaUnit.media_id == entry.media_id, MediaUnit.season_number == season_number)
        .limit(1)
    )
    if known is None:
        raise LibraryError("season_not_found", f"This item has no season {season_number}")
    existing = await session.scalar(
        select(LibrarySeasonScore).where(
            LibrarySeasonScore.entry_id == entry.id,
            LibrarySeasonScore.season_number == season_number,
        )
    )
    if existing is None:
        session.add(LibrarySeasonScore(entry_id=entry.id, season_number=season_number, score=score))
    else:
        existing.score = score
    await session.flush()


async def clear_season_score(
    session: AsyncSession, entry: LibraryEntry, season_number: int
) -> None:
    """Remove the score of one season (a no-op when there is none)."""
    await session.execute(
        delete(LibrarySeasonScore).where(
            LibrarySeasonScore.entry_id == entry.id,
            LibrarySeasonScore.season_number == season_number,
        )
    )


class SeasonState(StrEnum):
    """Where a user stands in one season."""

    NOT_STARTED = "not_started"
    WATCHING = "watching"
    COMPLETED = "completed"


@dataclass(slots=True)
class SeasonSummary:
    """One season of an entry's media: size, the user's progress, score and first-release year."""

    season_number: int  # 0 = specials
    unit_count: int
    completed_count: int
    state: SeasonState
    score: int | None
    year: int | None
    #: The season's name (``media_season``), or ``None`` when it has none.
    season_name: str | None = None


def _season_state(completed: int, total: int) -> SeasonState:
    if completed <= 0:
        return SeasonState.NOT_STARTED
    return SeasonState.COMPLETED if completed >= total else SeasonState.WATCHING


def _year_of(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return int(value.year)


async def season_summaries(
    session: AsyncSession, entries: Sequence[LibraryEntry]
) -> dict[int, list[SeasonSummary]]:
    """Per-season summaries for many entries in a constant number of queries (3).

    A season's ``unit_count`` is the number of its units that are out now (not the announced
    total), and seasons with nothing out yet are left out.
    Only media with at least one unit in a real season (``season_number > 0``) get a summary;
    seasonless media (anime, films, manga ...) are left out of the result. Seasons come
    sorted by number with the specials (season 0) last.
    """
    if not entries:
        return {}
    media_ids = {e.media_id for e in entries}
    entry_ids = [e.id for e in entries]
    now = utcnow()
    out_now = case((or_(MediaUnit.released_at.is_(None), MediaUnit.released_at <= now), 1), else_=0)
    per_season: dict[int, dict[int, tuple[int, int | None]]] = {}
    for media_id, season, n, first in await session.execute(
        select(
            MediaUnit.media_id,
            MediaUnit.season_number,
            func.sum(out_now),
            func.min(MediaUnit.released_at),
        )
        .where(MediaUnit.media_id.in_(media_ids), MediaUnit.kind.in_(PROGRESS_KINDS))
        .group_by(MediaUnit.media_id, MediaUnit.season_number)
    ):
        # A season whose episodes are all still to come is not shown yet.
        if n:
            per_season.setdefault(media_id, {})[season] = (int(n), _year_of(first))
    seasonal = {m: seasons for m, seasons in per_season.items() if any(sn > 0 for sn in seasons)}
    if not seasonal:
        return {}
    names = await season_names_for(session, seasonal.keys())
    done: dict[tuple[int, int], int] = {
        (entry_id, season): n
        for entry_id, season, n in await session.execute(
            select(UnitProgress.entry_id, MediaUnit.season_number, func.count())
            .join(MediaUnit, MediaUnit.id == UnitProgress.unit_id)
            .where(UnitProgress.entry_id.in_(entry_ids), MediaUnit.kind.in_(PROGRESS_KINDS))
            .group_by(UnitProgress.entry_id, MediaUnit.season_number)
        )
    }
    scores: dict[tuple[int, int], int] = {
        (entry_id, season): score
        for entry_id, season, score in await session.execute(
            select(
                LibrarySeasonScore.entry_id,
                LibrarySeasonScore.season_number,
                LibrarySeasonScore.score,
            ).where(LibrarySeasonScore.entry_id.in_(entry_ids))
        )
    }
    out: dict[int, list[SeasonSummary]] = {}
    for entry in entries:
        seasons = seasonal.get(entry.media_id)
        if not seasons:
            continue
        # Specials (0) last: key (season == 0, season).
        out[entry.id] = [
            SeasonSummary(
                season_number=sn,
                unit_count=total,
                completed_count=min(done.get((entry.id, sn), 0), total),
                state=_season_state(done.get((entry.id, sn), 0), total),
                score=scores.get((entry.id, sn)),
                year=year,
                # No source season names are stored yet, so the user's name is the one shown.
                season_name=resolve_season_name(None, names.get(entry.media_id, {}).get(sn)),
            )
            for sn, (total, year) in sorted(seasons.items(), key=lambda kv: (kv[0] == 0, kv[0]))
        ]
    return out


async def mark_season(
    session: AsyncSession, entry: LibraryEntry, season_number: int, *, completed: bool
) -> int:
    """Mark every episode of one season consumed (or not); returns units changed."""
    unit_ids = list(
        await session.scalars(
            select(MediaUnit.id).where(
                MediaUnit.media_id == entry.media_id,
                MediaUnit.season_number == season_number,
                MediaUnit.kind.in_(PROGRESS_KINDS),
            )
        )
    )
    if not unit_ids:
        raise LibraryError("season_not_found", f"This item has no season {season_number}")
    return await mark_units(
        session, entry, unit_ids=unit_ids, through_number=None, kind=None, completed=completed
    )


@dataclass(slots=True)
class LibraryStats:
    """Aggregate numbers for a user's library."""

    total: int
    by_status: dict[str, int]
    by_type: dict[str, int]
    mean_score: float | None
    units_consumed: dict[str, int]
    minutes_watched: int


async def stats(
    session: AsyncSession,
    user_id: int,
    media_type: MediaType | None = None,
    status: LibraryStatus | None = None,
    scope: MediaScope = None,
) -> LibraryStats:
    """Counts per status/type, mean score and consumption totals.

    The two count tables are faceted like the library's own filters: ``by_status`` (and
    ``total``) follow the selected ``media_type``, and ``by_type`` follows the selected
    ``status``, so the status tabs and the type chips always add up to the list on screen.
    Neither narrows itself, which keeps every tab and chip visible. Scores and consumption
    totals always cover the whole library.

    ``scope`` (a module's media types) narrows *everything*, including the totals and
    ``by_type``, to those types; the facets above then apply inside it. A ``media_type``
    outside the scope counts nothing.
    """
    by_status = {s.value: 0 for s in LibraryStatus}
    status_stmt = select(LibraryEntry.status, func.count()).where(LibraryEntry.user_id == user_id)
    shown = narrow(scope, media_type)  # what the status tabs count
    if shown is not None:
        status_stmt = status_stmt.join(Media, Media.id == LibraryEntry.media_id).where(
            in_scope(Media.media_type, shown)
        )
    for st, n in await session.execute(status_stmt.group_by(LibraryEntry.status)):
        by_status[st.value] = n
    by_type: dict[str, int] = {}
    consumed: dict[str, int] = {}
    type_stmt = (
        select(
            Media.media_type,
            func.count(),
            func.coalesce(func.sum(LibraryEntry.progress), 0),
        )
        .join(Media, Media.id == LibraryEntry.media_id)
        .where(LibraryEntry.user_id == user_id, in_scope(Media.media_type, scope))
    )
    for mtype, n, progress in await session.execute(type_stmt.group_by(Media.media_type)):
        consumed[mtype.value] = int(progress)
        if status is None:
            by_type[mtype.value] = n
    if status is not None:
        for mtype, n, _ in await session.execute(
            type_stmt.where(LibraryEntry.status == status).group_by(Media.media_type)
        ):
            by_type[mtype.value] = n
    mean = await session.scalar(
        select(func.avg(LibraryEntry.score))
        .join(Media, Media.id == LibraryEntry.media_id)
        .where(
            LibraryEntry.user_id == user_id,
            LibraryEntry.score.is_not(None),
            in_scope(Media.media_type, scope),
        )
    )
    minutes = await session.scalar(
        select(func.coalesce(func.sum(LibraryEntry.progress * Media.unit_duration_minutes), 0))
        .join(Media, Media.id == LibraryEntry.media_id)
        .where(
            LibraryEntry.user_id == user_id,
            Media.media_type.not_in((MediaType.MANGA, MediaType.BOOK)),
            in_scope(Media.media_type, scope),
        )
    )
    return LibraryStats(
        total=sum(by_status.values()),
        by_status=by_status,
        by_type=by_type,
        mean_score=round(float(mean), 1) if mean is not None else None,
        units_consumed=consumed,
        minutes_watched=int(minutes or 0),
    )


async def reopen_completed(
    session: AsyncSession, media_ids: Sequence[int] | None = None, *, now: datetime | None = None
) -> int:
    """Move ``completed`` entries back to ``current`` when more units are out than consumed.

    The scheduler's one write path for this (it already finds new units; dates passing is
    caught by the periodic sweep): an entry that was completed at 16/16 becomes 16/17 and
    ``current`` when episode 17 comes out. ``media_ids`` limits the sweep (default: every
    media with a completed entry). Does not commit; returns the number of entries moved.

    Entries are left alone when the user has consumed everything that is out, and for
    ``FINISHED`` media unless a counted unit was first stored after the entry was last
    touched (so data corrections to a finished show do not reopen old completions).
    ``completed_on`` and ``repeat_count`` are not touched. Emits no events.
    """
    stmt = (
        select(LibraryEntry)
        .join(Media, Media.id == LibraryEntry.media_id)
        .where(LibraryEntry.status == LibraryStatus.COMPLETED)
    )
    if media_ids is not None:
        if not media_ids:
            return 0
        stmt = stmt.where(LibraryEntry.media_id.in_(set(media_ids)))
    entries = list((await session.scalars(stmt)).unique())
    if not entries:
        return 0
    medias = {e.media_id: e.media for e in entries}.values()
    rows = await unit_rows_for(session, medias, now=now)
    moved = 0
    for entry in entries:
        media = entry.media
        if media.media_type is MediaType.BOOK:  # always fully released, nothing to reopen
            continue
        counted = rows.get(media.id)
        out = compute_units_out(
            media.release_status, media.unit_count, counted, latest_chapter_of(media)
        )
        if out is None or entry.progress >= out:
            continue
        if media.release_status is ReleaseStatus.FINISHED and not (
            counted and counted.newest_seen and counted.newest_seen > entry.updated_at
        ):
            continue
        entry.status = LibraryStatus.CURRENT
        moved += 1
    if moved:
        await session.flush()
    return moved
