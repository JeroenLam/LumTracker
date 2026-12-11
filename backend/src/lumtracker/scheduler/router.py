"""Admin API for background jobs."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from lumtracker.auth.deps import require_admin
from lumtracker.models import JobState
from lumtracker.scheduler.service import JobAlreadyRunning, SchedulerService, UnknownJob

router = APIRouter(
    prefix="/api/scheduler", tags=["scheduler"], dependencies=[Depends(require_admin)]
)


class JobOut(BaseModel):
    """A job and its last-run information."""

    name: str
    description: str
    interval_seconds: float
    running: bool
    next_run_at: datetime | None
    last_started_at: datetime | None
    last_finished_at: datetime | None
    last_status: str | None
    last_error: str | None
    last_summary: str | None
    run_count: int
    success_count: int
    failure_count: int


def _out(svc: SchedulerService, name: str, state: JobState | None) -> JobOut:
    spec = svc.jobs[name]
    return JobOut(
        name=name,
        description=spec.description,
        interval_seconds=spec.interval.total_seconds(),
        running=svc.is_running(name),
        next_run_at=svc.next_run_time(name),
        last_started_at=state.last_started_at if state else None,
        last_finished_at=state.last_finished_at if state else None,
        last_status=state.last_status if state else None,
        last_error=state.last_error if state else None,
        last_summary=state.last_summary if state else None,
        run_count=state.run_count if state else 0,
        success_count=state.success_count if state else 0,
        failure_count=state.failure_count if state else 0,
    )


def _service(request: Request) -> SchedulerService:
    svc: SchedulerService = request.app.state.scheduler
    return svc


Service = Annotated[SchedulerService, Depends(_service)]


@router.get("/jobs")
async def list_jobs(svc: Service) -> list[JobOut]:
    """State of every job."""
    states = await svc.states()
    return [_out(svc, name, state) for name, state in states.items()]


@router.post("/jobs/{name}/run", status_code=202)
async def run_job(name: str, svc: Service) -> JobOut:
    """Start a job now in the background (poll ``GET /jobs`` for the outcome)."""
    try:
        svc.start_in_background(name)
    except UnknownJob:
        raise HTTPException(404, f"Unknown job {name!r}") from None
    except JobAlreadyRunning:
        raise HTTPException(409, f"Job {name!r} is already running") from None
    return _out(svc, name, (await svc.states())[name])
