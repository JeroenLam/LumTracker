"""Runs automation rules when a ``NewUnitAvailable`` event is published.

Design guarantees (see ``docs/automation.md``):

* **Off by default**: a rule does nothing until ``enabled``; creating one never enables it.
* **Never blocks the bus**: :meth:`AutomationService.handle` only schedules a background task
  and returns, so a slow Sonarr cannot delay the scheduler or other subscribers. Every failure
  is caught, logged and recorded; nothing propagates.
* **Exactly once**: before an action runs, a ledger row ``(rule, unit, action)`` is claimed
  under a unique constraint. A duplicate or concurrent delivery finds the row and skips the
  unit; a failed action is recorded and *not* retried (so it can never run twice).
* **No duplicates across rules**: for one event a user's ``search`` runs once even if several
  of their rules match, and a ``notify`` is sent once even if several users have rules.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
from collections.abc import Callable, Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumtracker.integrations.base import MediaRef, UnitRef
from lumtracker.integrations.engine import SyncEngine
from lumtracker.models import (
    AutomationRule,
    AutomationRun,
    ExternalId,
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaUnit,
    User,
)
from lumtracker.notifications.service import NotificationService
from lumtracker.preferences.service import get_title_language, localized_titles
from lumtracker.scheduler.events import EventBus, NewUnitAvailable

logger = logging.getLogger(__name__)

#: Library statuses that count as "I am watching this" for a rule that covers every item.
WATCHING = (LibraryStatus.CURRENT, LibraryStatus.REPEATING)
ACTIONS = ("notify", "search")
MAX_DETAIL = 500


class AutomationService:
    """Subscribes to the event bus and executes the matching enabled rules."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        engine: SyncEngine,
        notifications: NotificationService,
    ) -> None:
        self._factory = session_factory
        self._engine = engine
        self._notifications = notifications
        self._unsubscribe: Callable[[], None] | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        #: Serialises claiming inside this process so one event's units are not split between
        #: two concurrent deliveries (the unique key stays the real guard).
        self._claim_lock = asyncio.Lock()

    # -- lifecycle --------------------------------------------------------------------

    def attach(self, bus: EventBus) -> None:
        """Start receiving events."""
        self._unsubscribe = bus.subscribe(NewUnitAvailable, self.handle)

    def detach(self) -> None:
        """Stop receiving events and cancel work that is still running."""
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        for task in list(self._tasks):
            task.cancel()

    async def drain(self) -> None:
        """Wait until the work scheduled so far has finished (used by tests and shutdown)."""
        while pending := [t for t in self._tasks if not t.done()]:
            await asyncio.gather(*pending, return_exceptions=True)

    async def handle(self, event: NewUnitAvailable) -> None:
        """Bus entry point: schedule :meth:`process` and return immediately."""
        task = asyncio.get_running_loop().create_task(self._safe(event))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _safe(self, event: NewUnitAvailable) -> None:
        try:
            await self.process(event)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("automation failed for media %s", event.media_id)

    # -- processing -------------------------------------------------------------------

    async def matching_rules(self, session: AsyncSession, event: NewUnitAvailable) -> list[int]:
        """Ids of the enabled rules that apply to ``event`` (oldest first)."""
        rows = await session.execute(
            select(AutomationRule.id, AutomationRule.media_id, LibraryEntry.status)
            .join(LibraryEntry, LibraryEntry.user_id == AutomationRule.user_id)
            .join(User, User.id == AutomationRule.user_id)
            .where(
                AutomationRule.enabled.is_(True),
                User.is_active.is_(True),
                LibraryEntry.media_id == event.media_id,
                (AutomationRule.media_id == event.media_id) | AutomationRule.media_id.is_(None),
            )
            .order_by(AutomationRule.id)
        )
        return [
            rule_id
            for rule_id, rule_media, status in rows
            if rule_media is not None or status in WATCHING
        ]

    async def process(self, event: NewUnitAvailable) -> None:
        """Run every matching rule for ``event``; one rule failing does not stop the others."""
        async with self._factory() as session:
            rule_ids = await self.matching_rules(session, event)
        if not rule_ids:
            return
        # Units already handled in this event: (action, scope) -> unit ids. Scope is the user
        # for search (their instances) and ``None`` for notify (channels are global).
        handled: dict[tuple[str, int | None], set[int]] = {}
        for rule_id in rule_ids:
            try:
                await self._run_rule(rule_id, event, handled)
            except Exception:
                logger.exception("automation rule %s failed", rule_id)

    async def _run_rule(
        self,
        rule_id: int,
        event: NewUnitAvailable,
        handled: dict[tuple[str, int | None], set[int]],
    ) -> None:
        async with self._factory() as session:
            rule = await session.get(AutomationRule, rule_id)
            if rule is None or not rule.enabled:
                return
            for action in ACTIONS:
                if not getattr(rule, action):
                    continue
                scope = rule.user_id if action == "search" else None
                done = handled.setdefault((action, scope), set())
                wanted = [u for u in event.unit_ids if u not in done]
                claimed = await self._claim(session, rule.id, action, wanted)
                done.update(wanted)  # claimed here, or by an earlier delivery: never run again
                if not claimed:
                    continue
                status, detail = await self._execute(action, rule, event, claimed)
                await self._finish(session, rule.id, action, claimed, status, detail)

    async def _claim(
        self, session: AsyncSession, rule_id: int, action: str, unit_ids: Sequence[int]
    ) -> list[int]:
        """Insert ledger rows for ``unit_ids``; returns those this call won (the rest ran)."""
        claimed: list[int] = []
        async with self._claim_lock:
            for unit_id in unit_ids:
                try:
                    async with session.begin_nested():
                        session.add(AutomationRun(rule_id=rule_id, unit_id=unit_id, action=action))
                except IntegrityError:
                    continue
                claimed.append(unit_id)
            await session.commit()
        return claimed

    async def _finish(
        self,
        session: AsyncSession,
        rule_id: int,
        action: str,
        unit_ids: Sequence[int],
        status: str,
        detail: str | None,
    ) -> None:
        runs = await session.scalars(
            select(AutomationRun).where(
                AutomationRun.rule_id == rule_id,
                AutomationRun.action == action,
                AutomationRun.unit_id.in_(unit_ids),
            )
        )
        for run in runs:
            run.status = status
            run.detail = detail[:MAX_DETAIL] if detail else None
        await session.commit()

    async def _execute(
        self, action: str, rule: AutomationRule, event: NewUnitAvailable, unit_ids: list[int]
    ) -> tuple[str, str | None]:
        """Perform one action; returns ``(status, detail)`` and never raises."""
        seasons = event.season_numbers or (0,) * len(event.unit_ids)
        rows = zip(event.unit_ids, event.numbers, seasons, strict=True)
        subset = [(u, n, s) for u, n, s in rows if u in unit_ids]
        narrowed = dataclasses.replace(
            event,
            unit_ids=tuple(u for u, _, _ in subset),
            numbers=tuple(n for _, n, _ in subset),
            season_numbers=tuple(s for _, _, s in subset) if event.season_numbers else (),
        )
        try:
            if action == "notify":
                return await self._notify(await self._localized(rule.user_id, narrowed))
            return await self._search(rule, narrowed)
        except Exception as exc:
            logger.warning("automation rule %s: %s failed: %s", rule.id, action, type(exc).__name__)
            return "failed", f"{type(exc).__name__}"

    async def _localized(self, user_id: int, event: NewUnitAvailable) -> NewUnitAvailable:
        """``event`` with its title in the rule owner's ``title_language``.

        Channels are server-wide, so the message uses the language of the user whose rule
        fires first (a notify goes out once per event). ``search`` keeps the stored title:
        it is used to match items on Sonarr/Radarr, not shown.
        """
        async with self._factory() as session:
            language = await get_title_language(session, user_id)
            shown = await localized_titles(session, [event.media_id], language)
        title = shown.get(event.media_id)
        return dataclasses.replace(event, title=title) if title else event

    async def _notify(self, event: NewUnitAvailable) -> tuple[str, str | None]:
        if not self._notifications.has_rule_channels():
            return "skipped", "no notification channel has rules_only = true"
        names = await self._notifications.notify_rules(event)
        if not names:
            return "skipped", "no rules_only channel accepted or delivered the event"
        return "ok", "sent to " + ", ".join(names)

    async def _search(
        self, rule: AutomationRule, event: NewUnitAvailable
    ) -> tuple[str, str | None]:
        async with self._factory() as session:
            media = await session.get(Media, event.media_id)
            if media is None:
                return "skipped", "media no longer exists"
            ids = {
                row.provider: row.external_id
                for row in await session.scalars(
                    select(ExternalId).where(ExternalId.media_id == media.id)
                )
            }
            units = list(
                await session.scalars(select(MediaUnit).where(MediaUnit.id.in_(event.unit_ids)))
            )
            ref = MediaRef(media.id, media.media_type.value, media.title, ids)
            refs = [UnitRef(u.season_number, u.number) for u in units]
        outcomes = await self._engine.search(rule.user_id, ref, refs)
        if not outcomes:
            return "skipped", "no enabled Sonarr/Radarr instance handles this item"
        searched = [o for o in outcomes if o.error is None and o.searches]
        errors = [f"{o.instance_name}: {o.error}" for o in outcomes if o.error is not None]
        for message in errors:
            logger.warning("automation search for %r failed on %s", media.title, message)
        if searched:
            note = "searched on " + ", ".join(o.instance_name for o in searched)
            return "ok", "; ".join([note, *errors])
        return "failed", "; ".join(errors)
