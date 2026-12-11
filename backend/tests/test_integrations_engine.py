"""The sync engine: runs, direction, conflicts, isolation, locks, logs, events, scheduling."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from integration_contract import make_session_factory
from lumtracker.config import IntegrationSettings, SchedulerSettings
from lumtracker.integrations import (
    ConflictPolicy,
    ConnectionStatus,
    IntegrationBusy,
    IntegrationSyncFinished,
    SecretBox,
    SyncDirection,
    SyncEngine,
    SyncResult,
    integration_job,
)
from lumtracker.integrations.errors import InstanceDisabled, UnknownInstance, WebhookQueueFull
from lumtracker.integrations.schema import encode_config, validate_config
from lumtracker.integrations.testing import (
    ExampleConfig,
    ExampleIntegration,
    ExampleRemote,
    RemoteItem,
)
from lumtracker.models import (
    ExternalId,
    IntegrationInstance,
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaFormat,
    MediaType,
    SyncLog,
)
from lumtracker.scheduler import EventBus
from lumtracker.scheduler.jobs import JobContext

BOX = SecretBox("e" * 32)
KEY = "k-correct-123"
T0 = datetime(2026, 1, 1, tzinfo=UTC)
CUR, DONE = LibraryStatus.CURRENT, LibraryStatus.COMPLETED


@dataclass
class Env:
    factory: async_sessionmaker[AsyncSession]
    user_id: int
    engine: SyncEngine
    events: list[IntegrationSyncFinished]
    clock: list[datetime]

    async def add_instance(self, **over: Any) -> int:
        cfg = validate_config(ExampleConfig, {"base_url": "http://x", "api_key": KEY})
        values: dict[str, Any] = {
            "integration_id": "example",
            "name": "Example one",
            "user_id": self.user_id,
            "enabled": True,
            "config": encode_config(ExampleConfig, cfg, BOX),
            "direction": SyncDirection.IN,
            "conflict_policy": ConflictPolicy.LUMTRACKER_WINS,
        }
        values.update(over)
        async with self.factory() as s:
            row = IntegrationInstance(**values)
            s.add(row)
            await s.commit()
            return row.id

    async def add_entry(
        self, ext_id: str, status: LibraryStatus = CUR, progress: int = 3, score: int | None = 50
    ) -> int:
        async with self.factory() as s:
            media = Media(media_type=MediaType.ANIME, format=MediaFormat.TV, title=f"Show {ext_id}")
            media.external_ids = [
                ExternalId(provider="example", external_id=ext_id, media_type=MediaType.ANIME)
            ]
            s.add(media)
            await s.flush()
            entry = LibraryEntry(
                user_id=self.user_id,
                media_id=media.id,
                status=status,
                progress=progress,
                score=score,
            )
            s.add(entry)
            await s.commit()
            return entry.id

    async def entry(self, ext_id: str) -> LibraryEntry:
        async with self.factory() as s:
            return (
                await s.execute(
                    select(LibraryEntry)
                    .join(ExternalId, ExternalId.media_id == LibraryEntry.media_id)
                    .where(ExternalId.external_id == ext_id)
                )
            ).scalar_one()

    async def instance(self, instance_id: int) -> IntegrationInstance:
        async with self.factory() as s:
            return await s.get(IntegrationInstance, instance_id)  # type: ignore[return-value]

    async def logs(self, instance_id: int) -> list[SyncLog]:
        async with self.factory() as s:
            stmt = select(SyncLog).where(SyncLog.instance_id == instance_id).order_by(SyncLog.id)
            return list((await s.execute(stmt)).scalars())


@pytest.fixture(autouse=True)
def remote() -> ExampleRemote:
    ExampleIntegration.remote = ExampleRemote()
    return ExampleIntegration.remote


@pytest.fixture
async def env(tmp_path: Path) -> AsyncIterator[Env]:
    db, factory, user_id = await make_session_factory(tmp_path / "e.db")
    bus = EventBus()
    seen: list[IntegrationSyncFinished] = []

    async def collect(e: IntegrationSyncFinished) -> None:
        seen.append(e)

    bus.subscribe(IntegrationSyncFinished, collect)
    clock = [T0]
    engine = SyncEngine(
        factory,
        BOX,
        bus,
        IntegrationSettings(log_retention=3),
        classes={"example": ExampleIntegration},
        clock=lambda: clock[0],
    )
    yield Env(factory, user_id, engine, seen, clock)
    await engine.stop()
    await db.dispose()


# -- directions and conflict policies ------------------------------------------------------


async def test_sync_in_applies_remote_changes_when_remote_wins(
    env: Env, remote: ExampleRemote
) -> None:
    await env.add_entry("1", CUR, 2, 40)
    remote.items["1"] = RemoteItem(DONE, 12, 90, T0)
    remote.items["404"] = RemoteItem(CUR, 1, None, T0)  # not in the library
    iid = await env.add_instance(conflict_policy=ConflictPolicy.REMOTE_WINS)
    out = await env.engine.run(iid)
    assert out.status == "success" and out.result.updated == 1 and out.result.skipped == 1
    assert out.result.conflicts == 1
    entry = await env.entry("1")
    assert (entry.status, entry.score) == (DONE, 90)
    inst = await env.instance(iid)
    assert (inst.last_status, inst.run_count, inst.success_count) == ("success", 1, 1)
    assert inst.last_summary and "1 updated" in inst.last_summary
    log = (await env.logs(iid))[0]
    assert (log.status, log.direction, log.trigger, log.updated) == ("success", "in", "manual", 1)
    assert log.finished_at == T0 and not log.error


async def test_lumtracker_wins_leaves_local_untouched(env: Env, remote: ExampleRemote) -> None:
    await env.add_entry("1", CUR, 2, 40)
    remote.items["1"] = RemoteItem(DONE, 12, 90, T0)
    out = await env.engine.run(await env.add_instance())
    assert out.result.updated == 0 and out.result.conflicts == 1
    assert (await env.entry("1")).score == 40


async def test_sync_out_pushes_local_and_creates_remote_items(
    env: Env, remote: ExampleRemote
) -> None:
    await env.add_entry("1", DONE, 12, 90)
    await env.add_entry("2", CUR, 1, None)
    remote.items["1"] = RemoteItem(CUR, 3, 10, T0)
    out = await env.engine.run(await env.add_instance(direction=SyncDirection.OUT))
    assert (out.result.created, out.result.updated, out.status) == (1, 1, "success")
    assert remote.items["1"].status == DONE and remote.items["2"].progress == 1


async def test_both_runs_in_then_out_and_newest_wins(env: Env, remote: ExampleRemote) -> None:
    e1 = await env.add_entry("1", CUR, 1, 10)
    async with env.factory() as s:  # local entry is older than the remote's change
        (await s.get(LibraryEntry, e1)).updated_at = T0 - timedelta(days=1)  # type: ignore[union-attr]
        await s.commit()
    remote.items["1"] = RemoteItem(DONE, 9, 80, T0)
    iid = await env.add_instance(
        direction=SyncDirection.BOTH, conflict_policy=ConflictPolicy.NEWEST_WINS
    )
    out = await env.engine.run(iid)
    assert out.status == "success"
    assert (await env.entry("1")).progress == 9  # remote was newer
    assert (await env.logs(iid))[0].direction == "both"


async def test_failed_in_skips_out(env: Env, remote: ExampleRemote) -> None:
    remote.down = True
    await env.add_entry("1")
    iid = await env.add_instance(direction=SyncDirection.BOTH)
    out = await env.engine.run(iid)
    assert out.status == "failed" and out.error == "server unreachable"
    assert remote.items == {}


# -- isolation, redaction, state -----------------------------------------------------------


async def test_item_errors_are_isolated_and_secrets_redacted(
    env: Env, remote: ExampleRemote
) -> None:
    for i in ("1", "2", "3"):
        await env.add_entry(i, CUR, 1, 10)
        remote.items[i] = RemoteItem(DONE, 5, 70, T0)
    remote.explode_on = {"2"}
    iid = await env.add_instance(conflict_policy=ConflictPolicy.REMOTE_WINS)
    out = await env.engine.run(iid)
    assert out.status == "partial" and out.result.failed == 1 and out.result.updated == 2
    assert (await env.entry("3")).progress == 5
    log = (await env.logs(iid))[0]
    assert log.status == "partial" and log.item_errors[0]["item"] == "2"
    assert KEY not in repr(log.item_errors) and "***" in log.item_errors[0]["message"]
    inst = await env.instance(iid)
    assert inst.last_status == "partial" and KEY not in (inst.last_error or "")
    assert inst.failure_count == 1


async def test_fatal_errors_are_redacted_everywhere(env: Env, remote: ExampleRemote) -> None:
    remote.down = remote.leak_key_in_errors = True
    iid = await env.add_instance()
    out = await env.engine.run(iid)
    assert out.status == "failed"
    log = (await env.logs(iid))[0]
    inst = await env.instance(iid)
    for text in (out.error, log.error, inst.last_error, env.events[-1].error):
        assert text and KEY not in text and "***" in text
    status = await env.engine.test_connection(iid)
    assert not status.ok and KEY not in status.message


async def test_unexpected_exceptions_do_not_escape(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(self: Any, ctx: Any) -> Any:
        raise ValueError("kaboom")

    monkeypatch.setattr(ExampleIntegration, "sync_in", boom)
    out = await env.engine.run(await env.add_instance())
    assert out.status == "failed" and out.error == "ValueError: kaboom"


async def test_connector_is_closed_after_every_run(env: Env, remote: ExampleRemote) -> None:
    await env.engine.run(await env.add_instance())
    assert remote.closed == 1
    remote.down = True
    await env.engine.run(await env.add_instance())
    assert remote.closed == 2


async def test_wrong_key_fails_run_and_test_safely(env: Env) -> None:
    iid = await env.add_instance()
    other = SyncEngine(
        env.factory,
        SecretBox("w" * 32),
        EventBus(),
        IntegrationSettings(),
        classes={"example": ExampleIntegration},
    )
    out = await other.run(iid)
    assert out.status == "failed" and "cannot be decrypted" in (out.error or "")
    assert not (await other.test_connection(iid)).ok
    assert await other.rotate_credentials() == 0  # undecryptable rows are left alone


async def test_uninstalled_connector_fails_cleanly(env: Env) -> None:
    iid = await env.add_instance(integration_id="gone")
    out = await env.engine.run(iid)
    assert out.status == "failed" and "not installed" in (out.error or "")
    assert not (await env.engine.test_connection(iid)).ok


async def test_state_is_persisted(env: Env) -> None:
    iid = await env.add_instance()
    env.engine.submit_webhook(iid, {"id": "7", "status": "current", "progress": 2}, {})
    await asyncio.gather(*list(env.engine._inflight))
    assert (await env.instance(iid)).state == {"last_webhook": "7"}


async def test_timeout_is_a_failed_run(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(self: Any, ctx: Any) -> Any:
        await asyncio.sleep(5)

    monkeypatch.setattr(ExampleIntegration, "sync_in", slow)
    env.engine._settings = IntegrationSettings(run_timeout_seconds=0.05)
    out = await env.engine.run(await env.add_instance())
    assert out.status == "failed" and "timed out" in (out.error or "")


async def test_test_connection_timeout_and_details(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    iid = await env.add_instance()
    ok = await env.engine.test_connection(iid)
    assert ok.ok and ok.details == {"items": "0"}

    async def slow(self: Any) -> ConnectionStatus:
        await asyncio.sleep(5)
        return ConnectionStatus(True, "x")

    monkeypatch.setattr(ExampleIntegration, "test_connection", slow)
    monkeypatch.setattr("lumtracker.integrations.engine.TEST_TIMEOUT_SECONDS", 0.05)
    assert "timed out" in (await env.engine.test_connection(iid)).message
    with pytest.raises(UnknownInstance):
        await env.engine.test_connection(999)


# -- locking -------------------------------------------------------------------------------


async def test_runs_never_overlap(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    gate = asyncio.Event()
    iid_other: list[int] = []
    active = 0
    peak = 0

    async def slow(self: Any, ctx: Any) -> Any:
        nonlocal active, peak
        if ctx.instance_id == iid_other[0]:
            return SyncResult()
        active += 1
        peak = max(peak, active)
        await gate.wait()
        active -= 1
        return SyncResult()

    monkeypatch.setattr(ExampleIntegration, "sync_in", slow)
    iid = await env.add_instance()
    other = await env.add_instance(name="second")
    iid_other.append(other)
    task = env.engine.start_in_background(iid)
    assert env.engine.is_running(iid) and not env.engine.is_running(other)
    with pytest.raises(IntegrationBusy):
        await env.engine.run(iid)
    with pytest.raises(IntegrationBusy):
        env.engine.start_in_background(iid)
    # a webhook queues behind the running sync instead of overlapping it
    hook = env.engine.submit_webhook(iid, {"id": "1"}, {})
    # a different instance is independent
    await env.engine.run(other)
    await asyncio.sleep(0.05)
    assert not hook.done()
    gate.set()
    await asyncio.gather(task, hook)
    assert peak == 1
    assert not env.engine.is_running(iid)


async def test_webhook_queue_is_bounded(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    gate = asyncio.Event()

    async def slow(self: Any, ctx: Any, payload: Any, headers: Any) -> Any:
        await gate.wait()
        from lumtracker.integrations import SyncResult

        return SyncResult()

    monkeypatch.setattr(ExampleIntegration, "handle_webhook", slow)
    iid = await env.add_instance()
    for _ in range(20):
        env.engine.submit_webhook(iid, {}, {})
    with pytest.raises(WebhookQueueFull):
        env.engine.submit_webhook(iid, {}, {})
    gate.set()
    await asyncio.gather(*list(env.engine._inflight))
    env.engine.submit_webhook(iid, {}, {})  # room again
    await asyncio.gather(*list(env.engine._inflight))


async def test_disabled_and_unknown_instances(env: Env) -> None:
    iid = await env.add_instance(enabled=False)
    with pytest.raises(InstanceDisabled):
        await env.engine.run(iid)
    with pytest.raises(UnknownInstance):
        await env.engine.run(404)
    assert not env.engine.is_running(iid)
    assert await env.logs(iid) == []


# -- events, retention, lifecycle ----------------------------------------------------------


async def test_event_published_per_run(env: Env, remote: ExampleRemote) -> None:
    iid = await env.add_instance()
    await env.engine.run(iid, "schedule")
    (event,) = env.events
    assert (event.instance_id, event.integration_id, event.trigger) == (iid, "example", "schedule")
    assert (event.status, event.direction, event.name) == ("success", "in", "Example one")


async def test_log_retention(env: Env) -> None:
    iid = await env.add_instance()
    for _ in range(5):
        await env.engine.run(iid)
    logs = await env.logs(iid)
    assert len(logs) == 3 and [log.id for log in logs] == sorted(log.id for log in logs)
    assert (await env.instance(iid)).run_count == 5


async def test_deleting_instance_cascades_logs(env: Env) -> None:
    iid = await env.add_instance()
    await env.engine.run(iid)
    async with env.factory() as s:
        await s.delete(await s.get(IntegrationInstance, iid))
        await s.commit()
        assert await s.scalar(select(func.count()).select_from(SyncLog)) == 0


async def test_start_marks_interrupted_runs_and_rotates(env: Env) -> None:
    iid = await env.add_instance(last_status="running")
    async with env.factory() as s:
        s.add(
            SyncLog(
                instance_id=iid, trigger="manual", direction="in", status="running", started_at=T0
            )
        )
        await s.commit()
    old_cfg = (await env.instance(iid)).config
    rotating = SyncEngine(
        env.factory,
        SecretBox("n" * 32, previous=["e" * 32]),
        EventBus(),
        IntegrationSettings(),
        classes={"example": ExampleIntegration},
        clock=lambda: T0,
    )
    await rotating.start()
    inst = await env.instance(iid)
    assert inst.last_status == "failed" and "interrupted" in (inst.last_error or "")
    assert inst.config["api_key"] != old_cfg["api_key"]
    assert (await env.logs(iid))[0].status == "failed"
    # second start: nothing left to rotate
    assert await rotating.rotate_credentials() == 0
    out = await rotating.run(iid)
    assert out.status == "success"


async def test_stop_cancels_running_sync_and_records_it(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()

    async def hang(self: Any, ctx: Any) -> Any:
        started.set()
        await asyncio.sleep(30)

    monkeypatch.setattr(ExampleIntegration, "sync_in", hang)
    iid = await env.add_instance()
    env.engine.start_in_background(iid)
    await started.wait()
    await env.engine.stop()
    log = (await env.logs(iid))[0]
    assert log.status == "failed" and "interrupted" in (log.error or "")


# -- scheduling ----------------------------------------------------------------------------


async def test_run_due_respects_interval_enabled_and_busy(env: Env) -> None:
    manual = await env.add_instance(name="manual only")  # interval None
    due = await env.add_instance(name="due", interval_minutes=10)
    off = await env.add_instance(name="off", interval_minutes=10, enabled=False)
    fresh = await env.add_instance(name="fresh", interval_minutes=10, last_finished_at=T0)
    assert await env.engine.run_due() == (1, 0)  # only "due" (never ran)
    assert (await env.instance(due)).run_count == 1
    assert (await env.instance(manual)).run_count == 0 == (await env.instance(off)).run_count
    assert (await env.instance(fresh)).run_count == 0
    assert await env.engine.run_due() == (0, 0)  # just ran
    env.clock[0] = T0 + timedelta(minutes=10)
    assert await env.engine.run_due() == (2, 0)  # due again, and fresh is now due
    assert (await env.logs(due))[-1].trigger == "schedule"


async def test_run_due_skips_busy_instances(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    gate = asyncio.Event()

    async def slow(self: Any, ctx: Any) -> Any:
        await gate.wait()
        from lumtracker.integrations import SyncResult

        return SyncResult()

    monkeypatch.setattr(ExampleIntegration, "sync_in", slow)
    iid = await env.add_instance(interval_minutes=5)
    task = env.engine.start_in_background(iid)
    await asyncio.sleep(0)
    assert await env.engine.run_due() == (0, 1)
    gate.set()
    await task


async def test_scheduler_job(env: Env) -> None:
    await env.add_instance(interval_minutes=5)
    spec = integration_job(env.engine, SchedulerSettings(run_integrations_interval_minutes=2))
    assert spec.name == "run_integrations" and spec.interval == timedelta(minutes=2)
    ctx = JobContext(env.factory, None, EventBus(), lambda: T0)  # type: ignore[arg-type]
    result = await spec.func(ctx)
    assert result.processed == 1 and not result.errors
