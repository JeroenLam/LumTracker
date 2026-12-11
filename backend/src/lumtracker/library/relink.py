"""Re-link a library entry to a different media item ("wrong match" fixer).

A user's ``LibraryEntry`` points at one ``Media`` row. When the match was wrong (a sequel
instead of the first season, the manga instead of the anime), :func:`relink_entry` makes the
*same entry* point at the right work instead, so status, score, notes, dates and progress
survive. It never touches other users' entries, and it leaves the old ``Media`` row alone
(other users may track it, and ``ExternalId`` rows are unique per work).

Per-unit progress is carried over by unit identity ``(kind, season_number, number)``: a unit
the user consumed is marked on the target's unit with the same identity. Units without a
counterpart on the target cannot be carried over; they are *reported* (``unmapped_units``)
rather than dropped silently. The entry's ``progress`` / ``progress_volumes`` counters are
kept (clamped to the target's known size), so progress recorded only as a counter is
never lost.

When the user already tracks the target, the caller must opt in with ``merge=True``; the two
entries are then combined without losing data (see :func:`_merge_into`) and the source entry
is removed. The functions do not commit: the caller owns the transaction, so a failure rolls
everything back.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.library.service import LibraryError, sync_single_unit
from lumtracker.models import (
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaUnit,
    ProgressSource,
    UnitKind,
    UnitProgress,
)

#: (kind, season_number, number): identifies "the same unit" across two media items.
UnitKey = tuple[UnitKind, int, float]


@dataclass(slots=True)
class UnmappedUnit:
    """A consumed unit that has no counterpart on the target media."""

    kind: UnitKind
    season_number: int
    number: float
    title: str | None


@dataclass(slots=True)
class RelinkReport:
    """What a re-link did (or, for a preview, would do)."""

    entry: LibraryEntry
    source_media_id: int
    target_media_id: int
    #: The user's pre-existing entry for the target (set whether or not ``merge`` was used).
    target_entry_id: int | None
    merged: bool
    units_mapped: int = 0
    unmapped_units: list[UnmappedUnit] = field(default_factory=list)
    progress_before: int = 0
    progress_after: int = 0
    #: Progress was reduced to the target's known unit count.
    progress_clamped: bool = False


async def find_conflict(
    session: AsyncSession, entry: LibraryEntry, target_media_id: int
) -> LibraryEntry | None:
    """The user's other entry for ``target_media_id``, if any."""
    return await session.scalar(
        select(LibraryEntry).where(
            LibraryEntry.user_id == entry.user_id,
            LibraryEntry.media_id == target_media_id,
            LibraryEntry.id != entry.id,
        )
    )


def _clamp(value: int, limit: int | None) -> int:
    return value if limit is None else min(value, limit)


async def relink_entry(
    session: AsyncSession, entry: LibraryEntry, target: Media, *, merge: bool = False
) -> RelinkReport:
    """Point ``entry`` at ``target``; merge into the user's existing entry if ``merge``.

    Raises :class:`LibraryError` with code ``same_media`` (already linked there),
    ``media_type_mismatch`` or ``target_in_library`` (the user already tracks the target and
    ``merge`` was not given). On the merge path the returned ``entry`` is the surviving
    (previously existing) entry.
    """
    source = entry.media
    if target.id == source.id:
        raise LibraryError("same_media", "This entry is already linked to that work")
    if target.media_type is not source.media_type:
        raise LibraryError(
            "media_type_mismatch",
            f"Cannot re-link a {source.media_type.value} entry to a {target.media_type.value}",
        )
    existing = await find_conflict(session, entry, target.id)
    if existing is not None and not merge:
        raise LibraryError(
            "target_in_library",
            "You already track that work; confirm a merge to combine the two entries",
        )

    # Everything is read before anything is rewritten, so the report is exact.
    rows = (
        await session.execute(
            select(UnitProgress, MediaUnit)
            .join(MediaUnit, MediaUnit.id == UnitProgress.unit_id)
            .where(UnitProgress.entry_id == entry.id)
        )
    ).all()
    target_units: dict[UnitKey, int] = {
        (u.kind, u.season_number, u.number): u.id
        for u in await session.scalars(select(MediaUnit).where(MediaUnit.media_id == target.id))
    }
    carried: list[tuple[int, datetime, ProgressSource]] = []
    unmapped: list[UnmappedUnit] = []
    for progress, unit in rows:
        new_id = target_units.get((unit.kind, unit.season_number, unit.number))
        if new_id is None:
            unmapped.append(UnmappedUnit(unit.kind, unit.season_number, unit.number, unit.title))
        else:
            carried.append((new_id, progress.completed_at, progress.source))
    unmapped.sort(key=lambda u: (u.kind.value, u.season_number, u.number))

    report = RelinkReport(
        entry=entry,
        source_media_id=source.id,
        target_media_id=target.id,
        target_entry_id=existing.id if existing else None,
        merged=existing is not None,
        units_mapped=len(carried),
        unmapped_units=unmapped,
        progress_before=entry.progress,
    )
    await session.execute(delete(UnitProgress).where(UnitProgress.entry_id == entry.id))

    if existing is None:
        survivor = entry
        entry.media_id = target.id
        entry.media = target
        entry.progress = _clamp(entry.progress, target.unit_count)
        if entry.progress_volumes is not None:
            entry.progress_volumes = _clamp(entry.progress_volumes, target.volume_count)
        for unit_id, completed_at, src in carried:
            session.add(
                UnitProgress(
                    entry_id=entry.id, unit_id=unit_id, completed_at=completed_at, source=src
                )
            )
    else:
        survivor = existing
        await _merge_into(session, existing, entry, target, carried)
        await session.delete(entry)
    await session.flush()

    report.entry = survivor
    report.progress_clamped = survivor.progress < report.progress_before
    report.progress_after = survivor.progress
    await sync_single_unit(session, survivor)
    return report


async def _merge_into(
    session: AsyncSession,
    keep: LibraryEntry,
    drop: LibraryEntry,
    target: Media,
    carried: list[tuple[int, datetime, ProgressSource]],
) -> None:
    """Fold ``drop`` into ``keep`` (both already on ``target``) without losing information.

    * Per-unit progress is the union; for a unit both consumed, the earlier date wins.
    * ``progress`` / ``progress_volumes`` / ``repeat_count`` take the larger value.
    * ``score``: ``keep``'s if set, else ``drop``'s. ``status``: ``keep``'s unless it is
      still ``planning``, then ``drop``'s.
    * ``started_on`` is the earlier date, ``completed_on`` the later one.
    * ``notes`` are concatenated when both exist and differ.
    """
    have = {
        p.unit_id: p
        for p in (
            await session.scalars(select(UnitProgress).where(UnitProgress.entry_id == keep.id))
        )
    }
    for unit_id, completed_at, src in carried:
        current = have.get(unit_id)
        if current is None:
            session.add(
                UnitProgress(
                    entry_id=keep.id, unit_id=unit_id, completed_at=completed_at, source=src
                )
            )
        elif completed_at < current.completed_at:
            current.completed_at = completed_at

    keep.progress = _clamp(max(keep.progress, drop.progress), target.unit_count)
    if keep.progress_volumes is not None or drop.progress_volumes is not None:
        volumes = max(keep.progress_volumes or 0, drop.progress_volumes or 0)
        keep.progress_volumes = _clamp(volumes, target.volume_count)
    keep.repeat_count = max(keep.repeat_count, drop.repeat_count)
    if keep.score is None:
        keep.score = drop.score
    if keep.status is LibraryStatus.PLANNING:
        keep.status = drop.status
    starts = [d for d in (keep.started_on, drop.started_on) if d is not None]
    keep.started_on = min(starts) if starts else None
    ends = [d for d in (keep.completed_on, drop.completed_on) if d is not None]
    keep.completed_on = max(ends) if ends else None
    if drop.notes and drop.notes != keep.notes:
        keep.notes = f"{keep.notes}\n\n{drop.notes}" if keep.notes else drop.notes
    keep.created_at = min(keep.created_at, drop.created_at)
