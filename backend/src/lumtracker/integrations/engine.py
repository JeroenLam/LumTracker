"""The sync engine: runs instances, records the outcome, serialises runs per instance.

Responsibilities
================

* one run at a time per instance (a second manual run is refused with
  :class:`IntegrationBusy`; a scheduled tick is skipped; webhook deliveries queue up);
* direction handling (``in`` then ``out`` for ``both``; a crashed ``in`` skips ``out``);
* error isolation: a connector crash becomes a ``failed`` run, never an exception in the
  caller, and secrets are redacted from every stored or published string;
* persistence: a :class:`~lumtracker.models.SyncLog` row per run plus the ``last_*`` columns
  on the instance (the same pattern as the scheduler's ``job_state``);
* an :class:`~lumtracker.integrations.events.IntegrationSyncFinished` event per run.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumtracker.aggregation.service import AggregationService
from lumtracker.auth.throttle import LoginThrottle
from lumtracker.config import IntegrationSettings
from lumtracker.integrations.base import (
    ConnectionStatus,
    Integration,
    MediaInfo,
    MediaRef,
    SyncContext,
    SyncResult,
    UnitRef,
)
from lumtracker.integrations.crypto import Redactor, SecretBox
from lumtracker.integrations.errors import (
    CredentialError,
    InstanceDisabled,
    IntegrationBusy,
    IntegrationError,
    UnknownInstance,
    WebhookQueueFull,
)
from lumtracker.integrations.events import IntegrationSyncFinished
from lumtracker.integrations.schema import decode_config, rotate_stored
from lumtracker.models import IntegrationInstance, SyncDirection, SyncLog
from lumtracker.models.types import utcnow
from lumtracker.scheduler.events import EventBus

logger = logging.getLogger(__name__)

MAX_ITEM_ERRORS = 50
MAX_TEXT = 4000
MAX_ITEM_TEXT = 500
TEST_TIMEOUT_SECONDS = 30.0

Factory = Callable[[type[Integration[Any]], Any], Integration[Any]]


def _default_factory(cls: type[Integration[Any]], config: Any) -> Integration[Any]:
    return cls(config)


def _trim(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def describe_exception(exc: BaseException) -> str:
    """Message for a failure: connectors' own errors verbatim, anything else with its type."""
    if isinstance(exc, IntegrationError):
        return str(exc) or type(exc).__name__
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """Summary of a finished run (the full record is the :class:`SyncLog` row)."""

    log_id: int
    status: str
    result: SyncResult
    error: str | None


@dataclass(slots=True)
class _Loaded:
    """Snapshot of the instance taken when a run starts."""

    id: int
    integration_id: str
    name: str
    user_id: int
    enabled: bool
    config: dict[str, Any]
    state: dict[str, Any]
    direction: SyncDirection
    conflict_policy: Any
    interval_minutes: int | None


@dataclass(frozen=True, slots=True)
class InstanceMediaInfo:
    """One instance's answer about a media item (or why there is none)."""

    instance_id: int
    instance_name: str
    integration_id: str
    integration_name: str
    info: MediaInfo | None
    #: Short, redacted reason when the connector failed or timed out.
    error: str | None = None


@dataclass(frozen=True, slots=True)
class SearchOutcome:
    """What one instance did when asked to search (see :meth:`SyncEngine.search`)."""

    instance_id: int
    instance_name: str
    #: Search commands queued on the remote.
    searches: int
    #: Short, redacted reason when the connector failed or timed out.
    error: str | None = None


MEDIA_INFO_TIMEOUT_SECONDS = 8.0
SEARCH_TIMEOUT_SECONDS = 20.0


class SyncEngine:
    """Owns running instances. Safe to construct and use without ``start()``."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        box: SecretBox,
        events: EventBus,
        settings: IntegrationSettings,
        *,
        classes: dict[str, type[Integration[Any]]] | None = None,
        aggregation: AggregationService | None = None,
        clock: Callable[[], datetime] = utcnow,
        factory: Factory = _default_factory,
    ) -> None:
        self._factory = session_factory
        self._box = box
        self._events = events
        self._settings = settings
        #: id -> connector class. Mutable on purpose: tests add a fake connector here.
        self.classes: dict[str, type[Integration[Any]]] = classes if classes is not None else {}
        self._aggregation = aggregation
        self._clock = clock
        self._build = factory
        #: Sliding-window limiter for the public webhook endpoint (keyed by caller+instance).
        self.webhook_limiter = LoginThrottle(settings.webhook_rate_limit_per_minute, 60.0)
        self._locks: dict[int, asyncio.Lock] = {}
        self._claimed: set[int] = set()
        self._pending_webhooks: dict[int, int] = {}
        self._inflight: set[asyncio.Task[Any]] = set()

    # -- state ------------------------------------------------------------------------

    def _lock(self, instance_id: int) -> asyncio.Lock:
        return self._locks.setdefault(instance_id, asyncio.Lock())

    def is_running(self, instance_id: int) -> bool:
        """Whether a run of the instance is executing (or about to) in this process."""
        return instance_id in self._claimed or self._lock(instance_id).locked()

    def _claim(self, instance_id: int) -> None:
        if self.is_running(instance_id):
            raise IntegrationBusy(instance_id)
        self._claimed.add(instance_id)  # synchronously: no await between check and add

    # -- public API -------------------------------------------------------------------

    async def run(self, instance_id: int, trigger: str = "manual") -> RunOutcome:
        """Run an instance to completion and record it. Never raises for connector failures.

        Raises :class:`UnknownInstance`, :class:`InstanceDisabled` or :class:`IntegrationBusy`.
        """
        self._claim(instance_id)
        try:
            return await self._execute(instance_id, trigger, None)
        finally:
            self._claimed.discard(instance_id)

    def start_in_background(self, instance_id: int, trigger: str = "manual") -> asyncio.Task[Any]:
        """Claim the instance and run it as a task (for the manual-run endpoint)."""
        self._claim(instance_id)
        task = asyncio.get_running_loop().create_task(self._execute(instance_id, trigger, None))
        self._track(task, instance_id)
        return task

    def submit_webhook(
        self, instance_id: int, payload: dict[str, Any], headers: Mapping[str, str]
    ) -> asyncio.Task[Any]:
        """Queue a webhook delivery; it waits for a sync already running on the instance.

        Raises :class:`WebhookQueueFull` when too many deliveries are already waiting.
        """
        if self._pending_webhooks.get(instance_id, 0) >= self._settings.webhook_max_pending:
            raise WebhookQueueFull(instance_id)
        self._pending_webhooks[instance_id] = self._pending_webhooks.get(instance_id, 0) + 1
        task = asyncio.get_running_loop().create_task(
            self._execute(instance_id, "webhook", (payload, dict(headers)))
        )
        self._track(task, None)

        def done(_: asyncio.Task[Any]) -> None:
            left = self._pending_webhooks.get(instance_id, 1) - 1
            if left > 0:
                self._pending_webhooks[instance_id] = left
            else:
                self._pending_webhooks.pop(instance_id, None)

        task.add_done_callback(done)
        return task

    def _track(self, task: asyncio.Task[Any], claimed: int | None) -> None:
        self._inflight.add(task)

        def done(t: asyncio.Task[Any]) -> None:
            self._inflight.discard(t)
            if claimed is not None:
                self._claimed.discard(claimed)
            if not t.cancelled():
                t.exception()  # retrieved: failures are already logged and stored

        task.add_done_callback(done)

    async def test_connection(self, instance_id: int) -> ConnectionStatus:
        """Ask the connector to check its settings (no sync, nothing is recorded)."""
        loaded = await self._load(instance_id)
        redact = Redactor()
        connector: Integration[Any] | None = None
        try:
            cls = self._class(loaded.integration_id)
            config = decode_config(cls.config_model, loaded.config, self._box)
            redact = Redactor(config.secret_values())
            connector = self._build(cls, config)
            async with asyncio.timeout(TEST_TIMEOUT_SECONDS):
                status = await connector.test_connection()
            return ConnectionStatus(
                status.ok,
                redact(_trim(status.message, MAX_TEXT)),
                {k: redact(str(v)) for k, v in status.details.items()},
            )
        except TimeoutError:
            return ConnectionStatus(False, f"timed out after {TEST_TIMEOUT_SECONDS:.0f} s")
        except Exception as exc:
            return ConnectionStatus(False, redact(_trim(describe_exception(exc), MAX_TEXT)))
        finally:
            if connector is not None:
                with contextlib.suppress(Exception):
                    await connector.aclose()

    async def media_info(self, media: MediaRef) -> list[InstanceMediaInfo]:
        """Ask every enabled instance whose connector supports it about ``media``.

        Instances are queried concurrently with a short timeout. A failing instance yields an
        entry with ``error`` set instead of failing the call; instances that do not know the
        item (``None``) are omitted.
        """
        async with self._factory() as session:
            rows = list(
                await session.scalars(
                    select(IntegrationInstance)
                    .where(IntegrationInstance.enabled.is_(True))
                    .order_by(IntegrationInstance.id)
                )
            )
        loaded = [
            (row.id, row.integration_id, row.name, dict(row.config))
            for row in rows
            if (cls := self.classes.get(row.integration_id)) is not None
            and cls.capabilities.supports_media_info
        ]
        answers = await asyncio.gather(*(self._media_info_one(media, *item) for item in loaded))
        return [a for a in answers if a is not None]

    async def _media_info_one(
        self, media: MediaRef, instance_id: int, integration_id: str, name: str, raw: dict[str, Any]
    ) -> InstanceMediaInfo | None:
        cls = self.classes[integration_id]
        redact = Redactor()
        connector: Integration[Any] | None = None
        try:
            config = decode_config(cls.config_model, raw, self._box)
            redact = Redactor(config.secret_values())
            connector = self._build(cls, config)
            async with asyncio.timeout(MEDIA_INFO_TIMEOUT_SECONDS):
                info = await connector.media_info(media)
        except TimeoutError:
            return InstanceMediaInfo(instance_id, name, integration_id, cls.name, None, "timed out")
        except Exception as exc:
            return InstanceMediaInfo(
                instance_id,
                name,
                integration_id,
                cls.name,
                None,
                redact(_trim(describe_exception(exc), MAX_ITEM_TEXT)),
            )
        finally:
            if connector is not None:
                with contextlib.suppress(Exception):
                    await connector.aclose()
        if info is None:
            return None
        return InstanceMediaInfo(instance_id, name, integration_id, cls.name, info)

    async def search(
        self, user_id: int, media: MediaRef, units: Sequence[UnitRef]
    ) -> list[SearchOutcome]:
        """Ask every enabled search-capable instance of ``user_id`` to look for ``units``.

        Used by the automation rules. Instances are tried one after the other; a failure of
        one is captured in its outcome (redacted) and never stops the others or raises.
        Instances whose connector does not handle ``media`` (searches == 0) are omitted.
        """
        async with self._factory() as session:
            rows = list(
                await session.scalars(
                    select(IntegrationInstance)
                    .where(
                        IntegrationInstance.enabled.is_(True),
                        IntegrationInstance.user_id == user_id,
                    )
                    .order_by(IntegrationInstance.id)
                )
            )
        outcomes: list[SearchOutcome] = []
        for row in rows:
            cls = self.classes.get(row.integration_id)
            if cls is None or not cls.capabilities.supports_search:
                continue
            outcome = await self._search_one(cls, row.id, row.name, dict(row.config), media, units)
            if outcome.error is not None or outcome.searches:
                outcomes.append(outcome)
        return outcomes

    async def _search_one(
        self,
        cls: type[Integration[Any]],
        instance_id: int,
        name: str,
        raw: dict[str, Any],
        media: MediaRef,
        units: Sequence[UnitRef],
    ) -> SearchOutcome:
        redact = Redactor()
        connector: Integration[Any] | None = None
        try:
            config = decode_config(cls.config_model, raw, self._box)
            redact = Redactor(config.secret_values())
            connector = self._build(cls, config)
            async with asyncio.timeout(SEARCH_TIMEOUT_SECONDS):
                count = await connector.search_units(media, units)
            return SearchOutcome(instance_id, name, count)
        except TimeoutError:
            return SearchOutcome(instance_id, name, 0, "timed out")
        except Exception as exc:
            return SearchOutcome(
                instance_id, name, 0, redact(_trim(describe_exception(exc), MAX_ITEM_TEXT))
            )
        finally:
            if connector is not None:
                with contextlib.suppress(Exception):
                    await connector.aclose()

    # -- execution --------------------------------------------------------------------

    def _class(self, integration_id: str) -> type[Integration[Any]]:
        try:
            return self.classes[integration_id]
        except KeyError:
            raise IntegrationError(
                f"connector {integration_id!r} is not installed in this version"
            ) from None

    async def _load(self, instance_id: int) -> _Loaded:
        async with self._factory() as session:
            row = await session.get(IntegrationInstance, instance_id)
            if row is None:
                raise UnknownInstance(instance_id)
            return _Loaded(
                row.id,
                row.integration_id,
                row.name,
                row.user_id,
                row.enabled,
                dict(row.config),
                dict(row.state),
                row.direction,
                row.conflict_policy,
                row.interval_minutes,
            )

    async def _execute(
        self,
        instance_id: int,
        trigger: str,
        webhook: tuple[dict[str, Any], dict[str, str]] | None,
    ) -> RunOutcome:
        async with self._lock(instance_id):
            loaded = await self._load(instance_id)
            if not loaded.enabled:
                raise InstanceDisabled(instance_id)
            kind = "webhook" if webhook is not None else loaded.direction.value
            log_id = await self._record_start(loaded, trigger, kind)
            result = SyncResult()
            fatal: str | None = None
            redact = Redactor()
            connector: Integration[Any] | None = None
            state = dict(loaded.state)
            try:
                cls = self._class(loaded.integration_id)
                config = decode_config(cls.config_model, loaded.config, self._box)
                redact = Redactor(config.secret_values())
                connector = self._build(cls, config)
                ctx = SyncContext(
                    instance_id=loaded.id,
                    instance_name=loaded.name,
                    user_id=loaded.user_id,
                    direction=loaded.direction,
                    conflict_policy=loaded.conflict_policy,
                    trigger=trigger,
                    state=state,
                    session_factory=self._factory,
                    clock=self._clock,
                    aggregation=self._aggregation,
                )
                async with asyncio.timeout(self._settings.run_timeout_seconds):
                    if webhook is not None:
                        result.merge(await connector.handle_webhook(ctx, *webhook))
                    else:
                        if loaded.direction in (SyncDirection.IN, SyncDirection.BOTH):
                            result.merge(await connector.sync_in(ctx))
                        if loaded.direction in (SyncDirection.OUT, SyncDirection.BOTH):
                            result.merge(await connector.sync_out(ctx))
            except asyncio.CancelledError:
                await self._record_finish(
                    loaded, log_id, trigger, kind, result, "interrupted by shutdown", redact, state
                )
                raise
            except TimeoutError:
                fatal = f"timed out after {self._settings.run_timeout_seconds:.0f} s"
            except Exception as exc:
                fatal = describe_exception(exc)
                logger.warning(
                    "integration %s (%s) failed: %s",
                    loaded.id,
                    loaded.integration_id,
                    redact(fatal),
                )
            finally:
                if connector is not None:
                    with contextlib.suppress(Exception):
                        await connector.aclose()
            return await self._record_finish(
                loaded, log_id, trigger, kind, result, fatal, redact, state
            )

    # -- persistence ------------------------------------------------------------------

    async def _record_start(self, loaded: _Loaded, trigger: str, kind: str) -> int:
        now = self._clock()
        async with self._factory() as session:
            log = SyncLog(
                instance_id=loaded.id,
                trigger=trigger,
                direction=kind,
                started_at=now,
                status="running",
            )
            session.add(log)
            row = await session.get(IntegrationInstance, loaded.id)
            if row is None:
                raise UnknownInstance(loaded.id)
            row.last_started_at = now
            row.last_status = "running"
            row.run_count = (row.run_count or 0) + 1
            await session.commit()
            return log.id

    async def _record_finish(
        self,
        loaded: _Loaded,
        log_id: int,
        trigger: str,
        kind: str,
        result: SyncResult,
        fatal: str | None,
        redact: Redactor,
        state: dict[str, Any],
    ) -> RunOutcome:
        error = redact(_trim(fatal, MAX_TEXT)) if fatal else None
        item_errors = [
            {
                "item": redact(_trim(e.item, MAX_ITEM_TEXT)),
                "message": redact(_trim(e.message, MAX_ITEM_TEXT)),
            }
            for e in result.errors[:MAX_ITEM_ERRORS]
        ]
        status = "failed" if fatal else "partial" if result.failed or result.errors else "success"
        summary = redact(_trim(result.summary, 500))
        now = self._clock()
        async with self._factory() as session:
            log = await session.get(SyncLog, log_id)
            row = await session.get(IntegrationInstance, loaded.id)
            if log is not None:
                log.finished_at = now
                log.status = status
                log.created, log.updated = result.created, result.updated
                log.skipped, log.conflicts, log.failed = (
                    result.skipped,
                    result.conflicts,
                    result.failed,
                )
                log.summary = summary
                log.error = error
                log.item_errors = item_errors
            if row is not None:
                row.last_finished_at = now
                row.last_status = status
                row.last_summary = summary
                row.last_error = error or (item_errors[0]["message"] if item_errors else None)
                if status == "success":
                    row.success_count += 1
                else:
                    row.failure_count += 1
                if state != row.state:
                    row.state = state
                await self._prune(session, loaded.id)
            await session.commit()
        event = IntegrationSyncFinished(
            instance_id=loaded.id,
            integration_id=loaded.integration_id,
            name=loaded.name,
            trigger=trigger,
            direction=kind,
            status=status,
            created=result.created,
            updated=result.updated,
            skipped=result.skipped,
            conflicts=result.conflicts,
            failed=result.failed,
            finished_at=now,
            error=error,
        )
        await self._events.publish(event)
        return RunOutcome(log_id, status, result, error)

    async def _prune(self, session: AsyncSession, instance_id: int) -> None:
        """Keep only the newest ``log_retention`` log rows of the instance."""
        keep = (
            select(SyncLog.id)
            .where(SyncLog.instance_id == instance_id)
            .order_by(SyncLog.id.desc())
            .limit(self._settings.log_retention)
        )
        await session.flush()
        await session.execute(
            delete(SyncLog).where(SyncLog.instance_id == instance_id, SyncLog.id.not_in(keep))
        )

    # -- scheduling and lifecycle -----------------------------------------------------

    async def run_due(self) -> tuple[int, int]:
        """Run every enabled instance whose interval has elapsed.

        Returns ``(runs started, runs skipped because the instance was busy)``. An instance
        is due when it has an interval and either never finished a run or finished one at
        least ``interval`` ago.
        """
        now = self._clock()
        async with self._factory() as session:
            stmt = (
                select(IntegrationInstance)
                .where(
                    IntegrationInstance.enabled.is_(True),
                    IntegrationInstance.interval_minutes.is_not(None),
                )
                .order_by(IntegrationInstance.id)
            )
            rows = (await session.execute(stmt)).scalars().all()
            due = [
                r.id
                for r in rows
                if r.interval_minutes is not None
                and (
                    r.last_finished_at is None
                    or r.last_finished_at + timedelta(minutes=r.interval_minutes) <= now
                )
            ]
        ran = skipped = 0
        for instance_id in due:
            try:
                await self.run(instance_id, "schedule")
            except (IntegrationBusy, InstanceDisabled, UnknownInstance):
                skipped += 1
            else:
                ran += 1
        return ran, skipped

    async def start(self) -> None:
        """Startup housekeeping: close interrupted runs and re-encrypt under the current key."""
        now = self._clock()
        async with self._factory() as session:
            stuck = (
                await session.execute(select(SyncLog).where(SyncLog.status == "running"))
            ).scalars()
            for log in stuck:
                log.status = "failed"
                log.finished_at = now
                log.error = "interrupted (process stopped while running)"
            for row in await self._all_instances(session):
                if row.last_status == "running":
                    row.last_status = "failed"
                    row.last_finished_at = now
                    row.last_error = "interrupted (process stopped while running)"
                    row.failure_count += 1
            await session.commit()
        await self.rotate_credentials()

    @staticmethod
    async def _all_instances(session: AsyncSession) -> list[IntegrationInstance]:
        return list((await session.execute(select(IntegrationInstance))).scalars().all())

    async def rotate_credentials(self) -> int:
        """Re-encrypt every stored secret under the primary key; returns instances changed.

        Instances whose credentials cannot be decrypted (key lost) are left untouched and
        logged; the admin must re-enter them.
        """
        changed = 0
        async with self._factory() as session:
            for row in await self._all_instances(session):
                cls = self.classes.get(row.integration_id)
                if cls is None:
                    continue
                try:
                    rotated = rotate_stored(cls.config_model, row.config, self._box)
                except CredentialError:
                    logger.warning(
                        "integration %s: stored credentials cannot be decrypted; re-enter them",
                        row.id,
                    )
                    continue
                if rotated != row.config:
                    row.config = rotated
                    changed += 1
            await session.commit()
        return changed

    async def stop(self) -> None:
        """Cancel runs still in flight (they are recorded as interrupted)."""
        tasks = list(self._inflight)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
