"""The job catalogue. Jobs are idempotent: running one twice in a row does no extra work."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumtracker.aggregation.service import AggregationService
from lumtracker.config import SchedulerSettings
from lumtracker.library.service import reopen_completed
from lumtracker.models import LibraryEntry, Media, MediaUnit, ReleaseStatus
from lumtracker.scheduler.announce import announce_pending
from lumtracker.scheduler.events import EventBus

logger = logging.getLogger(__name__)

#: Statuses where new units may still appear (or are about to).
ACTIVE_STATUSES = (
    ReleaseStatus.RELEASING,
    ReleaseStatus.HIATUS,
    ReleaseStatus.NOT_YET_RELEASED,
)
MAX_ERRORS_KEPT = 5


@dataclass
class JobContext:
    """Everything a job needs."""

    session_factory: async_sessionmaker[AsyncSession]
    aggregation: AggregationService
    events: EventBus
    clock: Callable[[], datetime]


@dataclass
class JobResult:
    """What a run did; any ``errors`` make the run count as failed."""

    processed: int = 0
    events: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        """One-line description stored as ``last_summary``."""
        return f"{self.processed} processed, {self.events} events, {len(self.errors)} errors"


JobFunc = Callable[[JobContext], Awaitable[JobResult]]


@dataclass(frozen=True)
class JobSpec:
    """A named job and how often it runs."""

    name: str
    description: str
    interval: timedelta
    func: JobFunc


async def _library_media_ids(
    session: AsyncSession, statuses: tuple[ReleaseStatus, ...], *, exclude: bool = False
) -> list[int]:
    cond = Media.release_status.not_in(statuses) if exclude else Media.release_status.in_(statuses)
    stmt = (
        select(Media.id)
        .join(LibraryEntry, LibraryEntry.media_id == Media.id)
        .where(cond)
        .distinct()
        .order_by(Media.id)
    )
    return list((await session.execute(stmt)).scalars().all())


async def _refresh_media(
    ctx: JobContext, media_ids: list[int], result: JobResult, *, announce: bool
) -> None:
    """Refresh each item in its own transaction; one failure does not stop the others."""
    for media_id in media_ids:
        async with ctx.session_factory() as session:
            try:
                outcome = await ctx.aggregation.refresh(session, media_id)
                if not outcome.refreshed and outcome.warnings:
                    # Stale, but the providers could not help: retry next run, flag the run.
                    result.errors.append(f"media {media_id}: {'; '.join(outcome.warnings)}")
                events = await announce_pending(session, media_id, ctx.clock()) if announce else []
                await reopen_completed(session, [media_id], now=ctx.clock())
                await session.commit()
            except Exception as exc:
                await session.rollback()
                logger.warning("refresh of media %s failed: %s", media_id, exc)
                result.errors.append(f"media {media_id}: {exc}")
                continue
        result.processed += 1
        for event in events:
            await ctx.events.publish(event)
            result.events += 1


async def refresh_airing(ctx: JobContext) -> JobResult:
    """Refresh tracked items that are releasing, on hiatus or upcoming, per the refresh policy.

    The policy decides what is stale (a releasing item's units hourly, its synopsis every six
    hours), so running this often costs nothing extra. New units are announced afterwards.
    """
    async with ctx.session_factory() as session:
        ids = await _library_media_ids(session, ACTIVE_STATUSES)
    result = JobResult()
    await _refresh_media(ctx, ids, result, announce=True)
    return result


async def refresh_stale(ctx: JobContext) -> JobResult:
    """Refresh tracked items that are finished/cancelled once their (long) TTL expires."""
    async with ctx.session_factory() as session:
        ids = await _library_media_ids(session, ACTIVE_STATUSES, exclude=True)
    result = JobResult()
    await _refresh_media(ctx, ids, result, announce=True)
    return result


async def detect_new_units(ctx: JobContext) -> JobResult:
    """Announce units that on-demand refreshes stored since the last sweep (no provider calls).

    Also reopens completed entries whose media has more units out than they consumed, which
    catches episodes whose release date has simply passed since the last refresh.
    """
    async with ctx.session_factory() as session:
        stmt = (
            select(MediaUnit.media_id)
            .where(
                MediaUnit.announced_at.is_(None),
                MediaUnit.media_id.in_(select(LibraryEntry.media_id)),
            )
            .distinct()
            .order_by(MediaUnit.media_id)
        )
        ids = list((await session.execute(stmt)).scalars().all())
    result = JobResult()
    for media_id in ids:
        async with ctx.session_factory() as session:
            events = await announce_pending(session, media_id, ctx.clock())
            await session.commit()
        result.processed += 1
        for event in events:
            await ctx.events.publish(event)
            result.events += 1
    async with ctx.session_factory() as session:
        await reopen_completed(session, now=ctx.clock())
        await session.commit()
    return result


def build_jobs(settings: SchedulerSettings) -> dict[str, JobSpec]:
    """The job catalogue with intervals from settings."""
    specs = [
        JobSpec(
            "refresh_airing",
            "Refresh tracked releasing/upcoming items and announce new units",
            timedelta(minutes=settings.refresh_airing_interval_minutes),
            refresh_airing,
        ),
        JobSpec(
            "detect_new_units",
            "Announce units stored by on-demand refreshes",
            timedelta(minutes=settings.detect_new_units_interval_minutes),
            detect_new_units,
        ),
        JobSpec(
            "refresh_stale",
            "Refresh stale metadata of tracked finished items",
            timedelta(hours=settings.refresh_stale_interval_hours),
            refresh_stale,
        ),
    ]
    return {s.name: s for s in specs}
