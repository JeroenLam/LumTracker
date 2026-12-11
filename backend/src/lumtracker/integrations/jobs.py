"""Scheduler integration: one job that runs the instances whose interval has elapsed."""

from __future__ import annotations

from datetime import timedelta

from lumtracker.config import SchedulerSettings
from lumtracker.integrations.engine import SyncEngine
from lumtracker.scheduler.jobs import JobContext, JobResult, JobSpec

JOB_NAME = "run_integrations"


def integration_job(engine: SyncEngine, settings: SchedulerSettings) -> JobSpec:
    """The ``run_integrations`` job spec, bound to ``engine``.

    The job itself only ticks (every minute by default); *each instance* has its own interval
    and last-run state (see ``IntegrationInstance.interval_minutes``). Failures of an
    instance are recorded in its own sync log, not as errors of this job.
    """

    async def run_integrations(ctx: JobContext) -> JobResult:
        ran, _skipped = await engine.run_due()
        return JobResult(processed=ran)

    return JobSpec(
        JOB_NAME,
        "Run integration instances whose sync interval has elapsed",
        timedelta(minutes=settings.run_integrations_interval_minutes),
        run_integrations,
    )
