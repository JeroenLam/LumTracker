"""Scheduler admin API and application wiring."""

from __future__ import annotations

import asyncio
import threading
import time
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import PASSWORD
from lumtracker.config import SchedulerSettings, Settings
from lumtracker.main import create_app
from lumtracker.scheduler import EventBus, SchedulerService
from lumtracker.scheduler.jobs import JobContext, JobResult, JobSpec


def wait_for(c: TestClient, name: str, **expect: Any) -> dict[str, Any]:
    for _ in range(200):
        job = next(j for j in c.get("/api/scheduler/jobs").json() if j["name"] == name)
        if all(job[k] == v for k, v in expect.items()):
            return job  # type: ignore[no-any-return]
        time.sleep(0.02)
    raise AssertionError(f"job never reached {expect}: {job}")


def test_settings_default_enabled_but_tests_disable_it(client: TestClient) -> None:
    assert SchedulerSettings().enabled is True
    assert client.app.state.settings.scheduler.enabled is False  # type: ignore[attr-defined]
    assert isinstance(client.app.state.scheduler, SchedulerService)  # type: ignore[attr-defined]
    assert isinstance(client.app.state.events, EventBus)  # type: ignore[attr-defined]


def test_scheduler_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUMTRACKER_SCHEDULER__ENABLED", "true")
    monkeypatch.setenv("LUMTRACKER_SCHEDULER__REFRESH_AIRING_INTERVAL_MINUTES", "5")
    s = Settings().scheduler
    assert s.enabled and s.refresh_airing_interval_minutes == 5


def test_endpoints_require_authentication(client: TestClient) -> None:
    assert client.get("/api/scheduler/jobs").status_code == 401
    assert client.post("/api/scheduler/jobs/refresh_airing/run").status_code == 401


def test_endpoints_are_admin_only(auth_client: TestClient) -> None:
    r = auth_client.post(
        "/api/users", json={"username": "bob", "password": PASSWORD, "is_admin": False}
    )
    assert r.status_code == 201
    auth_client.post("/api/auth/logout")
    assert (
        auth_client.post(
            "/api/auth/login", json={"username": "bob", "password": PASSWORD}
        ).status_code
        == 200
    )
    assert auth_client.get("/api/scheduler/jobs").status_code == 403
    assert auth_client.post("/api/scheduler/jobs/refresh_airing/run").status_code == 403


def test_list_jobs_shows_never_run_state(auth_client: TestClient) -> None:
    jobs = auth_client.get("/api/scheduler/jobs").json()
    assert [j["name"] for j in jobs] == [
        "refresh_airing",
        "detect_new_units",
        "refresh_stale",
        "run_integrations",
    ]
    first = jobs[0]
    assert first["last_status"] is None and first["run_count"] == 0
    assert first["running"] is False and first["next_run_at"] is None
    assert first["interval_seconds"] == 1800


def test_manual_run_records_state(auth_client: TestClient) -> None:
    r = auth_client.post("/api/scheduler/jobs/detect_new_units/run")
    assert r.status_code == 202 and r.json()["name"] == "detect_new_units"
    job = wait_for(auth_client, "detect_new_units", last_status="success", running=False)
    assert job["run_count"] == 1 and job["last_finished_at"] is not None
    assert job["last_summary"] == "0 processed, 0 events, 0 errors"


def test_unknown_job_is_404(auth_client: TestClient) -> None:
    r = auth_client.post("/api/scheduler/jobs/nope/run")
    assert r.status_code == 404


def test_run_while_running_is_409(auth_client: TestClient) -> None:
    gate = threading.Event()

    async def slow(ctx: JobContext) -> JobResult:
        await asyncio.to_thread(gate.wait)
        return JobResult()

    scheduler: SchedulerService = auth_client.app.state.scheduler  # type: ignore[attr-defined]
    scheduler.jobs["slow"] = JobSpec("slow", "test job", timedelta(hours=1), slow)
    try:
        assert auth_client.post("/api/scheduler/jobs/slow/run").status_code == 202
        wait_for(auth_client, "slow", running=True, last_status="running")
        assert auth_client.post("/api/scheduler/jobs/slow/run").status_code == 409
    finally:
        gate.set()
    wait_for(auth_client, "slow", running=False, last_status="success")
    assert auth_client.post("/api/scheduler/jobs/slow/run").status_code == 202
    wait_for(auth_client, "slow", running=False, run_count=2)


def test_enabled_scheduler_starts_and_stops_with_the_app() -> None:
    settings = Settings(scheduler=SchedulerSettings(enabled=True, startup_delay_seconds=3600))
    with TestClient(create_app(settings)) as c:
        c.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD})
        jobs = c.get("/api/scheduler/jobs").json()
        assert all(j["next_run_at"] is not None for j in jobs)
        scheduler: SchedulerService = c.app.state.scheduler  # type: ignore[attr-defined]
    assert scheduler.next_run_time("refresh_airing") is None  # stopped on shutdown
