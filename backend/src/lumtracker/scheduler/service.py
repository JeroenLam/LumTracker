"""Runs jobs, records their state, and (optionally) schedules them with APScheduler."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumtracker.aggregation.service import AggregationService
from lumtracker.config import SchedulerSettings
from lumtracker.models import JobState
from lumtracker.models.types import utcnow
from lumtracker.scheduler.events import EventBus
from lumtracker.scheduler.jobs import MAX_ERRORS_KEPT, JobContext, JobResult, JobSpec, build_jobs

logger = logging.getLogger(__name__)


class UnknownJob(LookupError):
    """No job with that name."""


class JobAlreadyRunning(RuntimeError):
    """The job is running right now."""


class SchedulerService:
    """Owns the job catalogue and the persisted state of each job.

    Safe to construct without starting: manual runs work whether or not automatic scheduling
    is enabled.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        aggregation: AggregationService,
        events: EventBus,
        settings: SchedulerSettings,
        *,
        clock: Callable[[], datetime] = utcnow,
        jobs: dict[str, JobSpec] | None = None,
    ) -> None:
        self._factory = session_factory
        self._settings = settings
        self._clock = clock
        self._ctx = JobContext(session_factory, aggregation, events, clock)
        self.jobs = jobs if jobs is not None else build_jobs(settings)
        self._running: set[str] = set()
        self._inflight: set[asyncio.Task[JobResult | None]] = set()
        self._scheduler: AsyncIOScheduler | None = None

    # -- state ------------------------------------------------------------------------

    def is_running(self, name: str) -> bool:
        """Whether the job is executing in this process right now."""
        return name in self._running

    def next_run_time(self, name: str) -> datetime | None:
        """When APScheduler will next fire the job (``None`` if not scheduled)."""
        if self._scheduler is None:
            return None
        job = self._scheduler.get_job(name)
        return job.next_run_time if job is not None else None

    async def states(self) -> dict[str, JobState | None]:
        """Persisted state per job name (``None`` if the job never ran)."""
        async with self._factory() as session:
            rows = {r.name: r for r in (await session.execute(select(JobState))).scalars().all()}
        return {name: rows.get(name) for name in self.jobs}

    # -- running ----------------------------------------------------------------------

    def _spec(self, name: str) -> JobSpec:
        try:
            return self.jobs[name]
        except KeyError:
            raise UnknownJob(name) from None

    def _claim(self, name: str) -> JobSpec:
        spec = self._spec(name)
        if name in self._running:
            raise JobAlreadyRunning(name)
        self._running.add(name)  # claimed synchronously: no await between check and add
        return spec

    async def run(self, name: str) -> JobResult | None:
        """Run a job to completion and record the outcome; never raises for job failures.

        Raises :class:`UnknownJob` or :class:`JobAlreadyRunning`. Returns ``None`` if the run
        was cancelled by shutdown.
        """
        spec = self._claim(name)
        task = asyncio.current_task()
        if task is not None:
            self._inflight.add(task)
        try:
            return await self._execute(spec)
        finally:
            if task is not None:
                self._inflight.discard(task)

    def start_in_background(self, name: str) -> asyncio.Task[JobResult | None]:
        """Claim a job and run it as a task (for the manual-trigger endpoint)."""
        spec = self._claim(name)
        task = asyncio.get_running_loop().create_task(self._execute(spec))
        self._inflight.add(task)

        def done(t: asyncio.Task[JobResult | None]) -> None:
            self._inflight.discard(t)
            self._running.discard(name)  # also covers a task cancelled before it started

        task.add_done_callback(done)
        return task

    async def _execute(self, spec: JobSpec) -> JobResult | None:
        name = spec.name
        try:
            await self._record_start(name)
            try:
                result = await spec.func(self._ctx)
            except asyncio.CancelledError:
                await self._record_finish(name, JobResult(errors=["interrupted by shutdown"]))
                raise
            except Exception as exc:
                logger.exception("job %s crashed", name)
                result = JobResult(errors=[f"{type(exc).__name__}: {exc}"])
            await self._record_finish(name, result)
            return result
        finally:
            self._running.discard(name)

    async def _record_start(self, name: str) -> None:
        async with self._factory() as session:
            state = await session.get(JobState, name)
            if state is None:
                state = JobState(name=name)
                session.add(state)
            state.last_started_at = self._clock()
            state.last_status = "running"
            state.run_count = (state.run_count or 0) + 1
            await session.commit()

    async def _record_finish(self, name: str, result: JobResult) -> None:
        async with self._factory() as session:
            state = await session.get(JobState, name)
            assert state is not None
            ok = not result.errors
            state.last_finished_at = self._clock()
            state.last_status = "success" if ok else "failed"
            state.last_summary = result.summary
            state.last_error = None if ok else "\n".join(result.errors[:MAX_ERRORS_KEPT])
            if ok:
                state.success_count += 1
            else:
                state.failure_count += 1
            await session.commit()

    # -- lifecycle --------------------------------------------------------------------

    async def _mark_interrupted(self) -> None:
        """A job left ``running`` by a crash/kill did not finish: say so."""
        async with self._factory() as session:
            for state in (
                await session.execute(select(JobState).where(JobState.last_status == "running"))
            ).scalars():
                state.last_status = "failed"
                state.last_error = "interrupted (process stopped while running)"
                state.failure_count += 1
            await session.commit()

    async def _first_run(self, spec: JobSpec, state: JobState | None, now: datetime) -> datetime:
        """When to fire first: a job that finished within its interval is not repeated."""
        if state is not None and state.last_finished_at is not None:
            due = state.last_finished_at + spec.interval
            if due > now:
                return due
        return now + timedelta(seconds=self._settings.startup_delay_seconds)

    async def start(self) -> None:
        """Begin automatic scheduling (no-op if disabled in settings)."""
        if not self._settings.enabled or self._scheduler is not None:
            return
        await self._mark_interrupted()
        states = await self.states()
        now = self._clock()
        scheduler = AsyncIOScheduler(timezone="UTC")
        for name, spec in self.jobs.items():
            scheduler.add_job(
                self._tick,
                IntervalTrigger(seconds=spec.interval.total_seconds(), timezone="UTC"),
                args=[name],
                id=name,
                name=name,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=None,
                replace_existing=True,
                next_run_time=await self._first_run(spec, states[name], now),
            )
        scheduler.start()
        self._scheduler = scheduler
        logger.info("Scheduler started with jobs: %s", ", ".join(self.jobs))

    async def _tick(self, name: str) -> None:
        """APScheduler entry point: skip quietly if a manual run is in progress."""
        try:
            await self.run(name)
        except JobAlreadyRunning:
            logger.info("job %s skipped: already running", name)

    async def stop(self) -> None:
        """Stop scheduling and cancel jobs still running."""
        if self._scheduler is not None:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None
        tasks = list(self._inflight)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
