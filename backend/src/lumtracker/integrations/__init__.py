"""Integration framework: connectors, encrypted credentials and the sync engine.

Start with ``docs/writing-an-integration.md``. The public extension API is re-exported here.
"""

from __future__ import annotations

from lumtracker.aggregation.service import AggregationService
from lumtracker.config import Settings
from lumtracker.integrations.base import (
    Capabilities,
    ConnectionStatus,
    Integration,
    ItemError,
    SyncContext,
    SyncResult,
)
from lumtracker.integrations.conflict import (
    ItemState,
    Resolution,
    Winner,
    differs,
    resolve_conflict,
)
from lumtracker.integrations.crypto import Redactor, SecretBox, load_secret_box
from lumtracker.integrations.engine import SyncEngine
from lumtracker.integrations.errors import (
    ConfigInvalid,
    CredentialError,
    IntegrationBusy,
    IntegrationError,
    NotSupported,
)
from lumtracker.integrations.events import IntegrationSyncFinished
from lumtracker.integrations.jobs import integration_job
from lumtracker.integrations.registry import (
    load_builtin_integrations,
    register_integration,
    registered_integration_classes,
)
from lumtracker.integrations.schema import IntegrationConfig
from lumtracker.models.integrations import ConflictPolicy, SyncDirection
from lumtracker.scheduler import EventBus, SchedulerService

__all__ = [
    "Capabilities",
    "ConfigInvalid",
    "ConflictPolicy",
    "ConnectionStatus",
    "CredentialError",
    "Integration",
    "IntegrationBusy",
    "IntegrationConfig",
    "IntegrationError",
    "IntegrationSyncFinished",
    "ItemError",
    "ItemState",
    "NotSupported",
    "Redactor",
    "Resolution",
    "SecretBox",
    "SyncContext",
    "SyncDirection",
    "SyncEngine",
    "SyncResult",
    "Winner",
    "build_integrations",
    "differs",
    "integration_job",
    "load_secret_box",
    "load_builtin_integrations",
    "register_integration",
    "registered_integration_classes",
    "resolve_conflict",
]


def build_integrations(
    settings: Settings,
    session_factory: object,
    events: EventBus,
    aggregation: AggregationService,
    scheduler: SchedulerService,
    box: SecretBox,
) -> SyncEngine:
    """Load connectors, create the engine and register its scheduler job (used by ``main``)."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    assert isinstance(session_factory, async_sessionmaker)
    load_builtin_integrations()
    engine = SyncEngine(
        session_factory,
        box,
        events,
        settings.integrations,
        classes=registered_integration_classes(),
        aggregation=aggregation,
    )
    spec = integration_job(engine, settings.scheduler)
    scheduler.jobs[spec.name] = spec
    return engine
