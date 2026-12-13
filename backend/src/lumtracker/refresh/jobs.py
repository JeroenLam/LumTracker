"""In-memory background job for the bulk forced refresh.

Same shape as the import jobs (``portability/jobs.py``): an ``asyncio`` task owned by the app,
state in memory, finished jobs forgotten after ``ttl``. Unlike imports, only **one** refresh may
run at a time for the whole installation: it hits shared, rate-limited providers.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

from lumtracker.models.types import utcnow
from lumtracker.refresh.service import RefreshScope

logger = logging.getLogger(__name__)

DEFAULT_TTL = timedelta(hours=1)
#: How many errors and warnings a job keeps for the report.
MAX_KEPT = 5


class RefreshState(StrEnum):
    """Lifecycle of a refresh job."""

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class RefreshRunning(Exception):
    """A refresh is already in progress."""

    def __init__(self, job_id: str) -> None:
        super().__init__("A source data refresh is already running")
        self.job_id = job_id


@dataclass
class RefreshProgress:
    """Live counters of a run (also what the work function updates)."""

    total: int = 0
    processed: int = 0
    updated: int = 0
    unchanged: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: Warnings beyond the kept few.
    more_warnings: int = 0

    def error(self, message: str) -> None:
        """Record a failed item."""
        self.failed += 1
        if len(self.errors) < MAX_KEPT:
            self.errors.append(message)

    def warn(self, message: str) -> None:
        """Record a non-fatal problem of an item that was still refreshed."""
        if len(self.warnings) < MAX_KEPT:
            self.warnings.append(message)
        else:
            self.more_warnings += 1


@dataclass(eq=False)
class RefreshJob:
    """One bulk refresh."""

    id: str
    user_id: int
    scope: RefreshScope
    created_at: datetime
    state: RefreshState = RefreshState.PENDING
    progress: RefreshProgress = field(default_factory=RefreshProgress)
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    task: asyncio.Task[None] | None = None

    @property
    def active(self) -> bool:
        """Not finished yet."""
        return self.state in (RefreshState.PENDING, RefreshState.RUNNING)


Work = Callable[[RefreshProgress], Awaitable[None]]


class RefreshJobManager:
    """Starts the (single) refresh job and remembers recent ones."""

    def __init__(
        self, ttl: timedelta = DEFAULT_TTL, *, clock: Callable[[], datetime] = utcnow
    ) -> None:
        self._ttl = ttl
        self._clock = clock
        self._jobs: dict[str, RefreshJob] = {}

    def purge(self) -> None:
        """Forget finished jobs older than the TTL."""
        cutoff = self._clock() - self._ttl
        for job_id in [
            j.id
            for j in self._jobs.values()
            if j.finished_at is not None and j.finished_at < cutoff
        ]:
            del self._jobs[job_id]

    def active(self) -> RefreshJob | None:
        """The unfinished job, whoever started it."""
        return next((j for j in self._jobs.values() if j.active), None)

    def latest_for(self, user_id: int) -> RefreshJob | None:
        """The user's most recently created job still remembered."""
        self.purge()
        mine = [j for j in self._jobs.values() if j.user_id == user_id]
        return max(mine, key=lambda j: j.created_at, default=None)

    def start(self, user_id: int, scope: RefreshScope, work: Work) -> RefreshJob:
        """Run ``work`` in the background. Raises :class:`RefreshRunning` if one is active."""
        self.purge()
        running = self.active()
        if running is not None:
            raise RefreshRunning(running.id)
        job = RefreshJob(
            id=uuid.uuid4().hex, user_id=user_id, scope=scope, created_at=self._clock()
        )
        self._jobs[job.id] = job
        job.task = asyncio.create_task(self._run(job, work), name=f"refresh-{job.id}")
        return job

    async def _run(self, job: RefreshJob, work: Work) -> None:
        job.state = RefreshState.RUNNING
        job.started_at = self._clock()
        try:
            await work(job.progress)
            job.state = RefreshState.DONE
        except asyncio.CancelledError:
            job.state = RefreshState.FAILED
            job.error = "cancelled: the server is shutting down"
            raise
        except Exception:
            logger.exception("Refresh job %s crashed", job.id)
            job.state = RefreshState.FAILED
            job.error = "unexpected error"
        finally:
            job.finished_at = self._clock()

    async def shutdown(self) -> None:
        """Cancel the running job and wait for it to stop."""
        tasks = [j.task for j in self._jobs.values() if j.task is not None and not j.task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
