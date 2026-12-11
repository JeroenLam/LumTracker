"""Events published on the app's :class:`~lumtracker.scheduler.events.EventBus`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class IntegrationSyncFinished:
    """A run of an integration instance ended (successfully or not).

    Published after the run is stored, once per run. Delivery is in-process and best effort.
    Never carries credentials; ``error`` is already redacted.
    """

    instance_id: int
    integration_id: str
    name: str
    #: ``manual``, ``schedule`` or ``webhook``.
    trigger: str
    #: What ran: ``in``, ``out``, ``both`` or ``webhook``.
    direction: str
    #: ``success``, ``partial`` or ``failed``.
    status: str
    created: int
    updated: int
    skipped: int
    conflicts: int
    failed: int
    finished_at: datetime
    error: str | None = None
