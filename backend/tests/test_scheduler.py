"""Scheduler: events, exactly-once unit detection, job state, failure handling, concurrency."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumtracker.aggregation.service import AggregationService
from lumtracker.config import SchedulerSettings
from lumtracker.db import create_engine, create_session_factory, run_migrations, run_migrations_sync
from lumtracker.models import (
    JobState,
    LibraryEntry,
    Media,
    MediaType,
    MediaUnit,
    ReleaseStatus,
    UnitKind,
    User,
)
from lumtracker.providers import UnitInfo
from lumtracker.scheduler import (
    EventBus,
    JobAlreadyRunning,
    NewUnitAvailable,
    SchedulerService,
    UnknownJob,
)
from lumtracker.scheduler.jobs import JobContext, JobResult, JobSpec, build_jobs
from test_aggregation_service import Clock, World, det, frieren_world, make_service

T0 = datetime(2026, 1, 1, 12, tzinfo=UTC)


def eps(*numbers: int) -> list[UnitInfo]:
    return [UnitInfo(kind=UnitKind.EPISODE, number=n) for n in numbers]


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def world() -> World:
    w = frieren_world()
    w.units[("anilist", "154587")] = eps(1, 2)
    w.units[("jikan", "52991")] = eps(1, 2)
    return w


@pytest.fixture
async def factory(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    url = f"sqlite+aiosqlite:///{tmp_path / 'sched.db'}"
    await run_migrations(url)
    engine = create_engine(url)
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


@pytest.fixture
def aggregation(world: World, clock: Clock) -> AggregationService:
    return make_service(world, clock)


@pytest.fixture
def bus() -> EventBus:
    return EventBus()


@pytest.fixture
def seen(bus: EventBus) -> list[NewUnitAvailable]:
    log: list[NewUnitAvailable] = []

    async def handler(event: NewUnitAvailable) -> None:
        log.append(event)

    bus.subscribe(NewUnitAvailable, handler)
    return log


def make_scheduler(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    bus: EventBus,
    clock: Clock,
    settings: SchedulerSettings | None = None,
    jobs: dict[str, JobSpec] | None = None,
) -> SchedulerService:
    return SchedulerService(
        factory, aggregation, bus, settings or SchedulerSettings(), clock=clock, jobs=jobs
    )


async def track(factory: async_sessionmaker[AsyncSession], media_id: int, at: datetime) -> None:
    """Put a media item in someone's library as of ``at``."""
    async with factory() as s:
        user = (await s.execute(select(User))).scalars().first()
        if user is None:
            user = User(username="u", created_at=at)
            s.add(user)
            await s.flush()
        s.add(LibraryEntry(user_id=user.id, media_id=media_id, created_at=at))
        await s.commit()


async def import_frieren(
    factory: async_sessionmaker[AsyncSession], aggregation: AggregationService
) -> int:
    async with factory() as s:
        media = (await aggregation.materialize(s, "anilist", "154587", MediaType.ANIME)).media
        await s.commit()
        return media.id


async def refresh_on_demand(
    factory: async_sessionmaker[AsyncSession], aggregation: AggregationService, media_id: int
) -> None:
    async with factory() as s:
        await aggregation.refresh(s, media_id)
        await s.commit()


# --- event bus ------------------------------------------------------------------------


async def test_bus_delivers_by_type_and_survives_failing_handlers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bus = EventBus()
    got: list[str] = []

    async def good(event: str) -> None:
        got.append(event)

    async def bad(event: str) -> None:
        raise RuntimeError("nope")

    bus.subscribe(str, bad)
    unsubscribe = bus.subscribe(str, good)
    assert await bus.publish("a") == 1
    assert await bus.publish(42) == 0  # nobody subscribed to int
    unsubscribe()
    unsubscribe()  # idempotent
    assert await bus.publish("b") == 0
    assert got == ["a"]
    assert "event handler failed" in caplog.text


# --- exactly-once new unit detection --------------------------------------------------


async def test_first_import_does_not_announce_back_catalogue(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    bus: EventBus,
    clock: Clock,
    seen: list[NewUnitAvailable],
) -> None:
    media_id = await import_frieren(factory, aggregation)
    await track(factory, media_id, clock.now)
    sched = make_scheduler(factory, aggregation, bus, clock)
    clock.now += timedelta(hours=2)
    await sched.run("detect_new_units")
    await sched.run("refresh_airing")
    assert seen == []
    async with factory() as s:
        units = (await s.execute(select(MediaUnit))).scalars().all()
    assert len(units) == 2 and all(u.announced_at is not None for u in units)


async def test_new_unit_is_announced_exactly_once_across_runs_and_restarts(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    world: World,
    bus: EventBus,
    clock: Clock,
    seen: list[NewUnitAvailable],
) -> None:
    media_id = await import_frieren(factory, aggregation)
    await track(factory, media_id, clock.now)
    sched = make_scheduler(factory, aggregation, bus, clock)

    clock.now += timedelta(hours=2)  # units TTL (1h) expired, metadata TTL (6h) not
    world.units[("anilist", "154587")] = eps(1, 2, 3)
    result = await sched.run("refresh_airing")
    assert result is not None and result.events == 1 and not result.errors
    assert len(seen) == 1
    event = seen[0]
    assert (event.media_id, event.kind, event.numbers) == (media_id, UnitKind.EPISODE, (3.0,))
    assert event.media_type is MediaType.ANIME and event.title == "Sousou no Frieren"
    assert len(event.unit_ids) == 1 and event.detected_at == clock.now

    # Repeated runs, forced refreshes and a "restarted" scheduler never re-emit.
    await sched.run("refresh_airing")
    await sched.run("detect_new_units")
    async with factory() as s:
        await aggregation.refresh(s, media_id, force=True)
        await s.commit()
    restarted = make_scheduler(factory, aggregation, EventBus(), clock)
    await restarted.run("refresh_airing")
    await restarted.run("detect_new_units")
    assert len(seen) == 1

    # A further unit is announced once, on its own.
    clock.now += timedelta(hours=2)
    world.units[("anilist", "154587")] = eps(1, 2, 3, 4, 5)
    await sched.run("refresh_airing")
    assert [e.numbers for e in seen] == [(3.0,), (4.0, 5.0)]


async def test_detect_new_units_announces_units_stored_by_on_demand_refresh(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    world: World,
    bus: EventBus,
    clock: Clock,
    seen: list[NewUnitAvailable],
) -> None:
    media_id = await import_frieren(factory, aggregation)
    await track(factory, media_id, clock.now)
    clock.now += timedelta(hours=2)
    world.units[("anilist", "154587")] = eps(1, 2, 3)
    await refresh_on_demand(factory, aggregation, media_id)  # e.g. a user opened the page
    sched = make_scheduler(factory, aggregation, bus, clock)
    result = await sched.run("detect_new_units")
    assert result is not None and result.processed == 1 and result.events == 1
    assert [e.numbers for e in seen] == [(3.0,)]
    result = await sched.run("detect_new_units")
    assert result is not None and result.processed == 0 and len(seen) == 1


async def test_units_seen_before_tracking_began_are_not_news(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    world: World,
    bus: EventBus,
    clock: Clock,
    seen: list[NewUnitAvailable],
) -> None:
    media_id = await import_frieren(factory, aggregation)
    clock.now += timedelta(hours=2)
    world.units[("anilist", "154587")] = eps(1, 2, 3)
    await refresh_on_demand(factory, aggregation, media_id)  # nobody tracks it yet
    sched = make_scheduler(factory, aggregation, bus, clock)
    await sched.run("detect_new_units")  # untracked: nothing to do, nothing stamped
    async with factory() as s:
        pending = (
            (await s.execute(select(MediaUnit).where(MediaUnit.announced_at.is_(None))))
            .scalars()
            .all()
        )
    assert [u.number for u in pending] == [3]

    clock.now += timedelta(hours=1)
    await track(factory, media_id, clock.now)  # now tracked; episode 3 is old news
    await sched.run("detect_new_units")
    assert seen == []
    clock.now += timedelta(hours=2)
    world.units[("anilist", "154587")] = eps(1, 2, 3, 4)
    await sched.run("refresh_airing")
    assert [e.numbers for e in seen] == [(4.0,)]


async def test_events_are_grouped_per_unit_kind(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    world: World,
    bus: EventBus,
    clock: Clock,
    seen: list[NewUnitAvailable],
) -> None:
    media_id = await import_frieren(factory, aggregation)
    await track(factory, media_id, clock.now)
    clock.now += timedelta(hours=1)
    async with factory() as s:
        s.add_all(
            [
                MediaUnit(
                    media_id=media_id, kind=UnitKind.EPISODE, number=7, first_seen_at=clock.now
                ),
                MediaUnit(
                    media_id=media_id, kind=UnitKind.CHAPTER, number=1, first_seen_at=clock.now
                ),
                MediaUnit(
                    media_id=media_id, kind=UnitKind.EPISODE, number=8, first_seen_at=clock.now
                ),
            ]
        )
        await s.commit()
    await make_scheduler(factory, aggregation, bus, clock).run("detect_new_units")
    assert {(e.kind, e.numbers) for e in seen} == {
        (UnitKind.EPISODE, (7.0, 8.0)),
        (UnitKind.CHAPTER, (1.0,)),
    }


# --- refresh selection ----------------------------------------------------------------


async def test_refresh_airing_only_touches_tracked_active_items_per_policy(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    world: World,
    bus: EventBus,
    clock: Clock,
) -> None:
    tracked = await import_frieren(factory, aggregation)
    world.details[("anilist", "9")] = det(
        "anilist",
        "9",
        title="Untracked",
        cross_references={},
        release_status=ReleaseStatus.RELEASING,
    )
    async with factory() as s:
        untracked = (await aggregation.materialize(s, "anilist", "9", MediaType.ANIME)).media.id
        await s.commit()
    await track(factory, tracked, clock.now)
    sched = make_scheduler(factory, aggregation, bus, clock)

    before = world.calls[("anilist", "get_units")]
    result = await sched.run("refresh_airing")  # everything is fresh: policy says no work
    assert result is not None and result.processed == 1
    assert world.calls[("anilist", "get_units")] == before

    clock.now += timedelta(hours=7)  # metadata (6h) stale too
    await sched.run("refresh_airing")
    assert world.calls[("anilist", "get")] == 3  # two imports + one refresh (tracked only)
    async with factory() as s:
        other = await s.get(Media, untracked)
    assert other is not None and other.metadata_refreshed_at == T0


async def test_refresh_stale_covers_finished_items_after_their_long_ttl(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    world: World,
    bus: EventBus,
    clock: Clock,
) -> None:
    world.details[("anilist", "154587")] = world.details[("anilist", "154587")].model_copy(
        update={"release_status": ReleaseStatus.FINISHED}
    )
    media_id = await import_frieren(factory, aggregation)
    await track(factory, media_id, clock.now)
    sched = make_scheduler(factory, aggregation, bus, clock)
    airing = await sched.run("refresh_airing")
    assert airing is not None and airing.processed == 0  # finished: not its job
    await sched.run("refresh_stale")
    assert world.calls[("anilist", "get")] == 1  # still fresh (30 day TTL)
    clock.now += timedelta(days=31)
    await sched.run("refresh_stale")
    assert world.calls[("anilist", "get")] == 2


# --- state, failure ---------------------------------------------------------------------


async def test_state_is_recorded_and_accumulates(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    bus: EventBus,
    clock: Clock,
) -> None:
    sched = make_scheduler(factory, aggregation, bus, clock)
    assert (await sched.states())["refresh_airing"] is None
    clock.now = T0 + timedelta(minutes=1)
    await sched.run("refresh_airing")
    clock.now = T0 + timedelta(minutes=5)
    await sched.run("refresh_airing")
    state = (await sched.states())["refresh_airing"]
    assert state is not None
    assert (state.run_count, state.success_count, state.failure_count) == (2, 2, 0)
    assert state.last_status == "success" and state.last_error is None
    assert state.last_started_at == state.last_finished_at == clock.now
    assert state.last_summary == "0 processed, 0 events, 0 errors"


async def test_failing_provider_marks_job_failed_without_raising(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    world: World,
    bus: EventBus,
    clock: Clock,
    seen: list[NewUnitAvailable],
) -> None:
    media_id = await import_frieren(factory, aggregation)
    await track(factory, media_id, clock.now)
    sched = make_scheduler(factory, aggregation, bus, clock)

    # Units stale and every unit provider down: nothing could be refreshed.
    clock.now += timedelta(hours=2)
    world.broken |= {("anilist", "get_units"), ("jikan", "get_units")}
    result = await sched.run("refresh_airing")
    assert result is not None and len(result.errors) == 1
    state = (await sched.states())["refresh_airing"]
    assert state is not None and state.last_status == "failed"
    assert state.last_error is not None and f"media {media_id}" in state.last_error
    assert state.failure_count == 1 and state.last_finished_at is not None

    # Metadata stale and the primary provider down: the refresh itself raises.
    clock.now += timedelta(hours=7)
    world.broken |= {("anilist", "get"), ("jikan", "get")}
    result = await sched.run("refresh_airing")
    assert result is not None and "no provider" in result.errors[0]

    # Recovery on the next run; failure counters stay as history.
    world.broken.clear()
    world.units[("anilist", "154587")] = eps(1, 2, 3)
    result = await sched.run("refresh_airing")
    assert result is not None and not result.errors and result.events == 1
    state = (await sched.states())["refresh_airing"]
    assert state is not None
    assert (state.last_status, state.last_error) == ("success", None)
    assert (state.run_count, state.success_count, state.failure_count) == (3, 1, 2)
    assert len(seen) == 1


async def test_one_bad_item_does_not_stop_the_others(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    world: World,
    bus: EventBus,
    clock: Clock,
) -> None:
    good = await import_frieren(factory, aggregation)
    world.details[("anilist", "9")] = det(
        "anilist", "9", title="Other", cross_references={}, release_status=ReleaseStatus.RELEASING
    )
    async with factory() as s:
        other = (await aggregation.materialize(s, "anilist", "9", MediaType.ANIME)).media.id
        await s.commit()
    await track(factory, good, clock.now)
    await track(factory, other, clock.now)
    clock.now += timedelta(hours=7)
    del world.details[("anilist", "9")]  # vanished upstream
    result = await make_scheduler(factory, aggregation, bus, clock).run("refresh_airing")
    assert result is not None and result.processed == 1 and len(result.errors) == 1
    assert f"media {other}" in result.errors[0]


async def test_crashing_job_is_recorded_as_failed(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    bus: EventBus,
    clock: Clock,
) -> None:
    async def boom(ctx: JobContext) -> JobResult:
        raise RuntimeError("kaput")

    jobs = {"boom": JobSpec("boom", "x", timedelta(hours=1), boom)}
    sched = make_scheduler(factory, aggregation, bus, clock, jobs=jobs)
    result = await sched.run("boom")
    assert result is not None and result.errors == ["RuntimeError: kaput"]
    state = (await sched.states())["boom"]
    assert state is not None and state.last_status == "failed" and state.last_error
    assert not sched.is_running("boom")


async def test_unknown_job(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    bus: EventBus,
    clock: Clock,
) -> None:
    sched = make_scheduler(factory, aggregation, bus, clock)
    with pytest.raises(UnknownJob):
        await sched.run("nope")
    with pytest.raises(UnknownJob):
        sched.start_in_background("nope")


# --- concurrency ----------------------------------------------------------------------


async def test_a_job_never_runs_concurrently_with_itself(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    bus: EventBus,
    clock: Clock,
) -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    runs = 0

    async def slow(ctx: JobContext) -> JobResult:
        nonlocal runs
        runs += 1
        started.set()
        await release.wait()
        return JobResult(processed=1)

    jobs = {"slow": JobSpec("slow", "x", timedelta(hours=1), slow)}
    sched = make_scheduler(factory, aggregation, bus, clock, jobs=jobs)
    task = sched.start_in_background("slow")
    await started.wait()
    assert sched.is_running("slow")
    with pytest.raises(JobAlreadyRunning):
        sched.start_in_background("slow")
    with pytest.raises(JobAlreadyRunning):
        await sched.run("slow")
    await sched._tick("slow")  # a scheduled tick during a manual run is skipped quietly
    release.set()
    result = await task
    assert result is not None and result.processed == 1 and runs == 1
    assert not sched.is_running("slow")
    await sched.run("slow")  # free again
    assert runs == 2


async def test_stop_cancels_running_jobs_and_records_interruption(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    bus: EventBus,
    clock: Clock,
) -> None:
    started = asyncio.Event()

    async def forever(ctx: JobContext) -> JobResult:
        started.set()
        await asyncio.sleep(3600)
        return JobResult()  # pragma: no cover

    jobs = {"forever": JobSpec("forever", "x", timedelta(hours=1), forever)}
    sched = make_scheduler(factory, aggregation, bus, clock, jobs=jobs)
    sched.start_in_background("forever")
    await started.wait()
    await sched.stop()
    state = (await sched.states())["forever"]
    assert state is not None and state.last_status == "failed"
    assert state.last_error == "interrupted by shutdown"
    assert not sched.is_running("forever")


# --- scheduling & restarts ------------------------------------------------------------


def enabled(**kw: float) -> SchedulerSettings:
    return SchedulerSettings(enabled=True, **kw)


async def test_disabled_scheduler_does_not_schedule(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    bus: EventBus,
    clock: Clock,
) -> None:
    sched = make_scheduler(factory, aggregation, bus, clock, SchedulerSettings(enabled=False))
    await sched.start()
    assert sched.next_run_time("refresh_airing") is None
    await sched.stop()


async def test_restart_does_not_rerun_a_job_that_finished_within_its_interval(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    bus: EventBus,
    clock: Clock,
) -> None:
    settings = enabled(startup_delay_seconds=30, refresh_airing_interval_minutes=60)
    first = make_scheduler(factory, aggregation, bus, clock, settings)
    clock.now = T0
    await first.run("refresh_airing")  # finishes at T0

    clock.now = T0 + timedelta(minutes=20)  # "restart" 20 minutes later
    second = make_scheduler(factory, aggregation, bus, clock, settings)
    await second.start()
    try:
        # Not due until T0 + 60min; never-run jobs start after the startup delay.
        assert second.next_run_time("refresh_airing") == T0 + timedelta(minutes=60)
        assert second.next_run_time("detect_new_units") == clock.now + timedelta(seconds=30)
        await second.start()  # idempotent
    finally:
        await second.stop()

    clock.now = T0 + timedelta(hours=3)  # restart after the interval has passed: due again
    third = make_scheduler(factory, aggregation, bus, clock, settings)
    await third.start()
    try:
        assert third.next_run_time("refresh_airing") == clock.now + timedelta(seconds=30)
    finally:
        await third.stop()


async def test_start_marks_runs_killed_midway_as_failed(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    bus: EventBus,
    clock: Clock,
) -> None:
    async with factory() as s:
        s.add(JobState(name="refresh_airing", last_status="running", last_started_at=T0))
        await s.commit()
    sched = make_scheduler(factory, aggregation, bus, clock, enabled())
    await sched.start()
    await sched.stop()
    state = (await sched.states())["refresh_airing"]
    assert state is not None and state.last_status == "failed"
    assert state.last_error is not None and "interrupted" in state.last_error
    assert state.failure_count == 1


async def test_apscheduler_fires_jobs_on_their_interval(
    factory: async_sessionmaker[AsyncSession],
    aggregation: AggregationService,
    bus: EventBus,
    clock: Clock,
) -> None:
    clock.now = datetime.now(UTC)  # APScheduler computes misfires against the real clock
    ticks = 0

    async def tick(ctx: JobContext) -> JobResult:
        nonlocal ticks
        ticks += 1
        return JobResult()

    jobs = {"tick": JobSpec("tick", "x", timedelta(milliseconds=50), tick)}
    sched = make_scheduler(
        factory, aggregation, bus, clock, enabled(startup_delay_seconds=0), jobs=jobs
    )
    await sched.start()
    try:
        for _ in range(100):
            if ticks >= 2:
                break
            await asyncio.sleep(0.05)
    finally:
        await sched.stop()
    assert ticks >= 2
    state = (await sched.states())["tick"]
    assert state is not None and state.run_count >= 2


# --- catalogue & migration ------------------------------------------------------------


def test_default_jobs_and_intervals() -> None:
    jobs = build_jobs(SchedulerSettings(refresh_airing_interval_minutes=10))
    assert list(jobs) == ["refresh_airing", "detect_new_units", "refresh_stale"]
    assert jobs["refresh_airing"].interval == timedelta(minutes=10)
    assert jobs["refresh_stale"].interval == timedelta(hours=24)


def test_migration_marks_existing_units_as_announced(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / 'old.db'}"
    run_migrations_sync(url, "0005")
    with closing(sqlite3.connect(tmp_path / "old.db")) as conn:
        conn.execute(
            "INSERT INTO media (id, media_type, release_status, title, is_adult, created_at, updated_at) VALUES (1, 'anime', 'releasing', 'X', 0, '2026-01-01', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO media_unit (id, media_id, kind, season_number, number) VALUES (1, 1, 'episode', 0, 1)"
        )
        conn.commit()
    run_migrations_sync(url)
    with closing(sqlite3.connect(tmp_path / "old.db")) as conn:
        first_seen, announced = conn.execute(
            "SELECT first_seen_at, announced_at FROM media_unit"
        ).fetchone()
    assert first_seen is not None and announced == first_seen


async def test_announce_pending_ignores_untracked_media(
    factory: async_sessionmaker[AsyncSession], aggregation: AggregationService, clock: Clock
) -> None:
    from lumtracker.scheduler.announce import announce_pending

    media_id = await import_frieren(factory, aggregation)
    async with factory() as s:
        assert await announce_pending(s, media_id, clock.now) == []
