"""In-memory background import jobs.

A job is an ``asyncio`` task owned by the app. State lives in memory only (an import that is
interrupted by a restart is simply re-run; entries already imported are skipped or updated by
the conflict policy). Finished jobs are forgotten after ``ttl``. One import may be active per
user at a time.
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
from lumtracker.portability.parsers import ImportParseError
from lumtracker.portability.schemas import CommitReport, Counters
from lumtracker.portability.service import UnmatchedItemsError
from lumtracker.providers import ProviderError

logger = logging.getLogger(__name__)

DEFAULT_TTL = timedelta(hours=1)
#: Failures whose message is meant for the user; anything else is reported generically.
_PUBLIC_ERRORS = (ImportParseError, UnmatchedItemsError, ProviderError, TimeoutError)

Work = Callable[[Counters], Awaitable[CommitReport]]


class JobState(StrEnum):
    """Lifecycle of an import job."""

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ActiveImportError(Exception):
    """The user already has an import that has not finished."""

    def __init__(self, job_id: str) -> None:
        super().__init__("An import is already running")
        self.job_id = job_id


@dataclass(eq=False)
class ImportJob:
    """One import run."""

    id: str
    user_id: int
    created_at: datetime
    state: JobState = JobState.PENDING
    counters: Counters = field(default_factory=Counters)
    report: CommitReport | None = None
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    task: asyncio.Task[None] | None = None

    @property
    def active(self) -> bool:
        """Not finished yet."""
        return self.state in (JobState.PENDING, JobState.RUNNING)


class ImportJobManager:
    """Creates, tracks and cleans up import jobs."""

    def __init__(
        self, ttl: timedelta = DEFAULT_TTL, *, clock: Callable[[], datetime] = utcnow
    ) -> None:
        self._ttl = ttl
        self._clock = clock
        self._jobs: dict[str, ImportJob] = {}

    def purge(self) -> None:
        """Forget finished jobs older than the TTL."""
        cutoff = self._clock() - self._ttl
        for job_id in [
            j.id
            for j in self._jobs.values()
            if j.finished_at is not None and j.finished_at < cutoff
        ]:
            del self._jobs[job_id]

    def active_for(self, user_id: int) -> ImportJob | None:
        """The user's unfinished job, if any."""
        return next((j for j in self._jobs.values() if j.user_id == user_id and j.active), None)

    def get(self, job_id: str, user_id: int) -> ImportJob | None:
        """A job, only for the user who started it."""
        self.purge()
        job = self._jobs.get(job_id)
        return job if job is not None and job.user_id == user_id else None

    def start(self, user_id: int, work: Work) -> ImportJob:
        """Run ``work`` in the background. Raises :class:`ActiveImportError` if one is active."""
        self.purge()
        running = self.active_for(user_id)
        if running is not None:
            raise ActiveImportError(running.id)
        job = ImportJob(id=uuid.uuid4().hex, user_id=user_id, created_at=self._clock())
        self._jobs[job.id] = job
        job.task = asyncio.create_task(self._run(job, work), name=f"import-{job.id}")
        return job

    async def _run(self, job: ImportJob, work: Work) -> None:
        job.state = JobState.RUNNING
        job.started_at = self._clock()
        try:
            job.report = await work(job.counters)
            job.state = JobState.DONE
        except asyncio.CancelledError:
            job.state = JobState.FAILED
            job.error = "cancelled: the server is shutting down"
            raise
        except _PUBLIC_ERRORS as exc:
            job.state = JobState.FAILED
            job.error = str(exc) or exc.__class__.__name__
        except Exception:
            logger.exception("Import job %s crashed", job.id)
            job.state = JobState.FAILED
            job.error = "unexpected error"
        finally:
            job.finished_at = self._clock()

    async def shutdown(self) -> None:
        """Cancel running jobs and wait for them to stop."""
        tasks = [j.task for j in self._jobs.values() if j.task is not None and not j.task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
