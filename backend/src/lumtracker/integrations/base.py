"""The connector contract: :class:`Integration`, its result types and the run context."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumtracker.aggregation.service import AggregationService
from lumtracker.integrations.conflict import ItemState, Resolution, resolve_conflict
from lumtracker.integrations.errors import IntegrationError, NotSupported
from lumtracker.integrations.schema import IntegrationConfig
from lumtracker.models.integrations import ConflictPolicy, SyncDirection


@dataclass(frozen=True, slots=True)
class Capabilities:
    """What a connector can do. Declared once, enforced by the registry and the API."""

    supports_in: bool = False  # sync_in: remote -> LumTracker
    supports_out: bool = False  # sync_out: LumTracker -> remote
    supports_webhook: bool = False  # handle_webhook: the remote pushes events to us
    supports_media_info: bool = False  # media_info: describe one media item (links, availability)
    supports_search: bool = False  # search_units: ask the remote to look for specific episodes


@dataclass(frozen=True, slots=True)
class MediaRef:
    """The media item a connector is asked about (read-only snapshot)."""

    media_id: int
    media_type: str
    title: str
    #: ``provider -> id`` for every known external id (``tvdb``, ``tmdb``, ``imdb``, ``mal``...).
    external_ids: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class UnitRef:
    """One episode/chapter/movie of a :class:`MediaRef` (what a search is asked to find)."""

    season_number: int
    number: float


@dataclass(frozen=True, slots=True)
class MediaLink:
    """A deep link shown on the media page, e.g. "Play in Jellyfin"."""

    label: str
    url: str


@dataclass(frozen=True, slots=True)
class UnitState:
    """Availability of one episode/movie on the remote (e.g. downloaded, downloading)."""

    season_number: int
    number: float
    #: ``available`` | ``downloading`` | ``queued`` | ``missing`` | ``unmonitored``.
    state: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class MediaInfo:
    """What a connector knows about one media item."""

    #: ``available`` | ``partial`` | ``downloading`` | ``monitored`` | ``missing`` | ``unknown``.
    status: str
    summary: str | None = None
    links: list[MediaLink] = field(default_factory=list)
    units: list[UnitState] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ConnectionStatus:
    """Outcome of :meth:`Integration.test_connection`."""

    ok: bool
    message: str
    #: Small non-secret facts worth showing, e.g. ``{"version": "4.0.1"}``.
    details: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ItemError:
    """One item that failed during a run."""

    item: str
    message: str


@dataclass
class SyncResult:
    """What one operation did. Counts are per *item* (a show, a movie, an entry)."""

    created: int = 0
    updated: int = 0
    skipped: int = 0  # looked at, nothing to do
    conflicts: int = 0  # both sides differed and the conflict policy decided
    failed: int = 0
    errors: list[ItemError] = field(default_factory=list)

    def add_error(self, item: str, message: str) -> None:
        """Record a failed item (also counts it in ``failed``)."""
        self.failed += 1
        self.errors.append(ItemError(item, message))

    @contextmanager
    def guard(self, item: str) -> Iterator[None]:
        """Isolate one item: an exception inside is recorded and the loop carries on.

        ::

            for show in shows:
                with result.guard(show.title):
                    ...  # may raise; the next show is still processed
        """
        try:
            yield
        except IntegrationError as exc:
            self.add_error(item, str(exc))
        except Exception as exc:
            self.add_error(item, f"{type(exc).__name__}: {exc}")

    def merge(self, other: SyncResult) -> None:
        """Add ``other``'s counts and errors to this result."""
        self.created += other.created
        self.updated += other.updated
        self.skipped += other.skipped
        self.conflicts += other.conflicts
        self.failed += other.failed
        self.errors.extend(other.errors)

    @property
    def summary(self) -> str:
        """One-line description for the sync log."""
        return (
            f"{self.created} created, {self.updated} updated, {self.skipped} skipped, "
            f"{self.conflicts} conflicts, {self.failed} failed"
        )


@dataclass
class SyncContext:
    """What the engine hands a connector for one run."""

    instance_id: int
    instance_name: str
    #: The LumTracker user whose library is synchronised.
    user_id: int
    #: The instance's configured direction and conflict policy.
    direction: SyncDirection
    conflict_policy: ConflictPolicy
    #: ``manual``, ``schedule`` or ``webhook``.
    trigger: str
    #: Connector-private memory persisted between runs (cursors, timestamps). JSON-serialisable
    #: and **not encrypted**: never put secrets here. Changes are saved when the run ends.
    state: dict[str, Any]
    session_factory: async_sessionmaker[AsyncSession]
    clock: Callable[[], datetime]
    #: Resolves and stores metadata for items the remote knows but LumTracker does not.
    aggregation: AggregationService | None = None
    log: logging.Logger = field(
        default_factory=lambda: logging.getLogger("lumtracker.integrations")
    )

    def now(self) -> datetime:
        """Current time from the engine's clock (a fake clock in tests)."""
        return self.clock()

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """One database transaction: commits on success, rolls back if the block raises.

        Use one per item so a failing item cannot undo the others.
        """
        async with self.session_factory() as session:
            try:
                yield session
            except BaseException:
                await session.rollback()
                raise
            await session.commit()

    def resolve(self, local: ItemState | None, remote: ItemState | None) -> Resolution:
        """:func:`resolve_conflict` under this instance's policy."""
        return resolve_conflict(local, remote, self.conflict_policy)


class Integration[C: IntegrationConfig](ABC):
    """Base class of every connector (Sonarr, Plex, ...). See ``docs/writing-an-integration.md``.

    Subclass, fill in the class attributes, implement :meth:`test_connection` and the
    operations your :attr:`capabilities` promise, and decorate with
    :func:`~lumtracker.integrations.registry.register_integration`.

    An instance is created per *run* from the stored configuration, so ``__init__`` should be
    cheap and ``self.config`` is always current. Never log or return ``self.config``'s secrets.
    """

    #: Stable lowercase id (``"sonarr"``). Stored in the database; never change it.
    id: ClassVar[str]
    #: Name shown in the UI.
    name: ClassVar[str]
    description: ClassVar[str]
    #: The settings model. ``SecretStr`` fields are encrypted and write-only.
    config_model: ClassVar[type[IntegrationConfig]]
    capabilities: ClassVar[Capabilities]

    def __init__(self, config: C) -> None:
        self.config = config

    def __repr__(self) -> str:
        return f"{type(self).__name__}(<config hidden>)"

    @abstractmethod
    async def test_connection(self) -> ConnectionStatus:
        """Check that the remote is reachable and the credentials work. Must not modify data.

        Return ``ConnectionStatus(False, reason)`` for an expected failure; raising is also
        fine (the engine reports it). Never raise secrets in the message.
        """

    async def sync_in(self, ctx: SyncContext) -> SyncResult:
        """Remote -> LumTracker. Required when ``capabilities.supports_in``."""
        raise NotSupported(f"{self.name} cannot import from the remote")

    async def sync_out(self, ctx: SyncContext) -> SyncResult:
        """LumTracker -> remote. Required when ``capabilities.supports_out``."""
        raise NotSupported(f"{self.name} cannot export to the remote")

    async def handle_webhook(
        self, ctx: SyncContext, payload: dict[str, Any], headers: Mapping[str, str]
    ) -> SyncResult:
        """Process one event pushed by the remote. Required when ``supports_webhook``.

        ``payload`` is the decoded JSON object; ``headers`` are lowercase-keyed request
        headers without credentials. The sender has already been authenticated.
        """
        raise NotSupported(f"{self.name} does not accept webhooks")

    async def media_info(self, media: MediaRef) -> MediaInfo | None:
        """Describe ``media`` on the remote, or ``None`` if it is not there.

        Required when ``supports_media_info``. Called when someone opens the media page, so it
        must be quick (the engine applies a short timeout) and read-only.
        """
        raise NotSupported(f"{self.name} cannot describe media items")

    async def search_units(self, media: MediaRef, units: Sequence[UnitRef]) -> int:
        """Ask the remote to look for ``units`` of ``media`` now; returns how many searches ran.

        Required when ``supports_search`` (used by the automation rules). Returns ``0`` when
        the connector does not handle this kind of media. Raises :class:`IntegrationError`
        when the remote refuses or does not know the item.
        """
        raise NotSupported(f"{self.name} cannot search for media")

    async def aclose(self) -> None:  # noqa: B027 - intentionally optional
        """Release clients/connections. Called after every run; must be idempotent."""
