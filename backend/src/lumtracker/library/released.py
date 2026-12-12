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

Known limit: AniList pads anime without a stored schedule with undated rows up to the
announced count; those count as out (null = out), so such a show reads as fully released.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Integer, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import Media, MediaType, MediaUnit, ReleaseStatus, UnitKind
from lumtracker.models.types import utcnow

#: The unit kind each media type is consumed in.
PROGRESS_KIND: Mapping[MediaType, UnitKind] = {
    MediaType.ANIME: UnitKind.EPISODE,
    MediaType.SERIES: UnitKind.EPISODE,
    MediaType.MANGA: UnitKind.CHAPTER,
    MediaType.MOVIE: UnitKind.MOVIE,
}


@dataclass(frozen=True, slots=True)
class UnitRows:
    """Counted unit rows of one media item (see the module docstring for what counts)."""

    total: int
    out: int
    #: Latest ``first_seen_at`` among the rows that are out (``None`` without any).
    newest_seen: datetime | None = None


def compute_units_out(
    release_status: ReleaseStatus, unit_count: int | None, rows: UnitRows | None
) -> int | None:
    """The released-unit count from already-gathered facts; ``None`` when unknown."""
    counted = rows if rows is not None and rows.total > 0 else None
    if release_status is ReleaseStatus.FINISHED:
        if unit_count is not None:
            return unit_count
        return counted.out if counted else None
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
    return {m.id: compute_units_out(m.release_status, m.unit_count, rows.get(m.id)) for m in medias}
