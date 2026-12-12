"""Tiny in-process async pub/sub.

Consumers (notifications, integrations) subscribe to an event *type*; publishers call
:meth:`EventBus.publish`. A failing handler is logged and never affects the publisher or the
other handlers.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from lumtracker.models.enums import MediaType, UnitKind

logger = logging.getLogger(__name__)

Handler = Callable[[Any], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class NewUnitAvailable:
    """New episodes/chapters appeared for a media item someone tracks.

    One event per ``(media, kind)`` per detection; ``unit_ids`` and ``numbers`` are parallel
    and ordered by season then number. Each unit is reported by exactly one event, ever.
    """

    media_id: int
    media_type: MediaType
    title: str
    kind: UnitKind
    unit_ids: tuple[int, ...]
    numbers: tuple[float, ...]
    detected_at: datetime
    #: Season of each unit, parallel to ``numbers`` (0 = no season / specials). May be empty
    #: for producers that do not know it.
    season_numbers: tuple[int, ...] = ()


class EventBus:
    """Dispatches events to handlers subscribed to the event's exact type."""

    def __init__(self) -> None:
        self._handlers: defaultdict[type, list[Handler]] = defaultdict(list)

    def subscribe[E](
        self, event_type: type[E], handler: Callable[[E], Awaitable[None]]
    ) -> Callable[[], None]:
        """Register ``handler``; returns a function that unsubscribes it."""
        self._handlers[event_type].append(handler)

        def unsubscribe() -> None:
            if handler in self._handlers[event_type]:
                self._handlers[event_type].remove(handler)

        return unsubscribe

    async def publish(self, event: object) -> int:
        """Deliver ``event`` to its handlers in subscription order; returns how many succeeded."""
        delivered = 0
        for handler in list(self._handlers.get(type(event), ())):
            try:
                await handler(event)
                delivered += 1
            except Exception:
                logger.exception("event handler failed for %s", type(event).__name__)
        return delivered
