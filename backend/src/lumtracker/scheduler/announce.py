"""Exactly-once detection of new units.

Every ``MediaUnit`` carries ``announced_at``. ``NULL`` means nobody has decided yet whether
it is news. :func:`announce_pending` decides inside the caller's transaction: it stamps the
units, so a unit can be reported at most once however often (or after how many restarts) the
detection runs. Events are returned for the caller to publish *after* committing.

A unit counts as news only if it first appeared after someone started tracking the media.
Back catalogue (imports, items added to a library later) is stamped silently.
"""

from __future__ import annotations

from datetime import datetime
from itertools import groupby

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import LibraryEntry, Media, MediaUnit
from lumtracker.scheduler.events import NewUnitAvailable


async def announce_pending(
    session: AsyncSession, media_id: int, now: datetime
) -> list[NewUnitAvailable]:
    """Stamp un-announced units of a tracked media item and return the events to publish.

    Items nobody tracks are left alone (nothing is stamped), so tracking them later does
    not make their old units look new: those are skipped by the ``first_seen_at`` rule.
    Does not commit.
    """
    tracked_since = (
        await session.execute(
            select(func.min(LibraryEntry.created_at)).where(LibraryEntry.media_id == media_id)
        )
    ).scalar_one()
    if tracked_since is None:
        return []
    pending = list(
        (
            await session.execute(
                select(MediaUnit)
                .where(MediaUnit.media_id == media_id, MediaUnit.announced_at.is_(None))
                .order_by(MediaUnit.kind, MediaUnit.season_number, MediaUnit.number)
            )
        )
        .scalars()
        .all()
    )
    if not pending:
        return []
    media = await session.get(Media, media_id)
    assert media is not None  # units reference it with a foreign key
    await session.execute(
        update(MediaUnit)
        .where(MediaUnit.id.in_([u.id for u in pending]))
        .values(announced_at=now)
        .execution_options(synchronize_session=False)
    )
    news = [u for u in pending if u.first_seen_at >= tracked_since]
    return [
        NewUnitAvailable(
            media_id=media_id,
            media_type=media.media_type,
            title=media.title,
            kind=kind,
            unit_ids=tuple(u.id for u in units),
            numbers=tuple(u.number for u in units),
            detected_at=now,
            season_numbers=tuple(u.season_number for u in units),
        )
        for kind, group in groupby(news, key=lambda u: u.kind)
        for units in [list(group)]
    ]
