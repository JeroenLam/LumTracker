"""A tiny reference connector backed by an in-memory "remote", for tests and as a template.

It is **not registered** in production (no ``@register_integration`` here, and this module is
not in ``connectors/``); tests register it explicitly. It mirrors the worked example in
``docs/writing-an-integration.md``: items are matched through ``ExternalId(provider="example")``,
conflicts go through ``ctx.resolve``, and each item is isolated with ``result.guard``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar

from pydantic import Field, SecretStr
from sqlalchemy import select

from lumtracker.integrations.base import (
    Capabilities,
    ConnectionStatus,
    Integration,
    MediaInfo,
    MediaLink,
    MediaRef,
    SyncContext,
    SyncResult,
    UnitState,
)
from lumtracker.integrations.conflict import ItemState, Winner
from lumtracker.integrations.errors import IntegrationError
from lumtracker.integrations.schema import IntegrationConfig
from lumtracker.library.service import apply_changes
from lumtracker.models import ExternalId, LibraryEntry, LibraryStatus

PROVIDER = "example"


class ExampleConfig(IntegrationConfig):
    """Settings of the example connector."""

    base_url: str = Field(title="Server URL", description="Where the server lives")
    api_key: SecretStr = Field(title="API key", description="Sent as a bearer token")
    token: SecretStr | None = None
    library: str = "default"
    batch_size: int = Field(default=50, ge=1, le=500)
    verbose: bool = False


@dataclass
class RemoteItem:
    """One item on the fake remote."""

    status: LibraryStatus
    progress: int
    score: int | None
    updated_at: datetime | None


@dataclass
class ExampleRemote:
    """The fake remote system. Tests set the knobs to provoke failures."""

    items: dict[str, RemoteItem] = field(default_factory=dict)
    valid_key: str = "k-correct-123"
    down: bool = False
    #: Item ids whose processing raises.
    explode_on: set[str] = field(default_factory=set)
    #: Make errors mention the credentials, to prove they get redacted.
    leak_key_in_errors: bool = False
    #: Make ``media_info`` raise (or hang) to prove errors/timeouts stay contained.
    media_info_fails: bool = False
    media_info_hangs: bool = False
    closed: int = 0


class ExampleIntegration(Integration[ExampleConfig]):
    """Syncs status/progress/score with the in-memory :class:`ExampleRemote`."""

    id: ClassVar[str] = "example"
    name: ClassVar[str] = "Example"
    description: ClassVar[str] = "In-memory reference connector (tests and documentation)."
    config_model: ClassVar[type[IntegrationConfig]] = ExampleConfig
    capabilities: ClassVar[Capabilities] = Capabilities(
        supports_in=True, supports_out=True, supports_webhook=True, supports_media_info=True
    )
    #: The "network": tests replace it.
    remote: ClassVar[ExampleRemote] = ExampleRemote()

    def _check(self) -> None:
        remote = type(self).remote
        key = self.config.api_key.get_secret_value()
        if remote.down:
            detail = f" (key {key})" if remote.leak_key_in_errors else ""
            raise IntegrationError(f"server unreachable{detail}")
        if key != remote.valid_key:
            raise IntegrationError("authentication failed")

    async def test_connection(self) -> ConnectionStatus:
        self._check()
        return ConnectionStatus(True, "Connected", {"items": str(len(type(self).remote.items))})

    async def _local(self, ctx: SyncContext, external_id: str) -> LibraryEntry | None:
        async with ctx.session() as session:
            return await session.scalar(
                select(LibraryEntry)
                .join(ExternalId, ExternalId.media_id == LibraryEntry.media_id)
                .where(
                    LibraryEntry.user_id == ctx.user_id,
                    ExternalId.provider == PROVIDER,
                    ExternalId.external_id == external_id,
                )
            )

    @staticmethod
    def _state(entry: LibraryEntry) -> ItemState:
        return ItemState(entry.status, entry.progress, entry.score, entry.updated_at)

    async def sync_in(self, ctx: SyncContext) -> SyncResult:
        self._check()
        remote = type(self).remote
        result = SyncResult()
        for ext_id, item in sorted(remote.items.items()):
            with result.guard(ext_id):
                if ext_id in remote.explode_on:
                    raise RuntimeError(f"boom (key {self.config.api_key.get_secret_value()})")
                async with ctx.session() as session:
                    entry = await session.scalar(
                        select(LibraryEntry)
                        .join(ExternalId, ExternalId.media_id == LibraryEntry.media_id)
                        .where(
                            LibraryEntry.user_id == ctx.user_id,
                            ExternalId.provider == PROVIDER,
                            ExternalId.external_id == ext_id,
                        )
                    )
                    if entry is None:
                        result.skipped += 1  # not in the library: this example never adds
                        continue
                    res = ctx.resolve(
                        self._state(entry),
                        ItemState(item.status, item.progress, item.score, item.updated_at),
                    )
                    result.conflicts += int(res.conflict)
                    if res.winner is Winner.REMOTE:
                        apply_changes(
                            entry,
                            entry.media,
                            {"status": item.status, "progress": item.progress, "score": item.score},
                        )
                        result.updated += 1
                    else:
                        result.skipped += 1
        return result

    async def sync_out(self, ctx: SyncContext) -> SyncResult:
        self._check()
        remote = type(self).remote
        result = SyncResult()
        async with ctx.session() as session:
            rows = (
                await session.execute(
                    select(LibraryEntry, ExternalId.external_id)
                    .join(ExternalId, ExternalId.media_id == LibraryEntry.media_id)
                    .where(LibraryEntry.user_id == ctx.user_id, ExternalId.provider == PROVIDER)
                    .order_by(ExternalId.external_id)
                )
            ).all()
        for entry, ext_id in rows:
            with result.guard(ext_id):
                if ext_id in remote.explode_on:
                    raise RuntimeError("cannot write")
                item = remote.items.get(ext_id)
                theirs = (
                    ItemState(item.status, item.progress, item.score, item.updated_at)
                    if item
                    else None
                )
                res = ctx.resolve(self._state(entry), theirs)
                result.conflicts += int(res.conflict)
                if res.winner is Winner.LOCAL and res.state is not None:
                    remote.items[ext_id] = RemoteItem(
                        entry.status, entry.progress, entry.score, ctx.now()
                    )
                    result.created += int(item is None)
                    result.updated += int(item is not None)
                else:
                    result.skipped += 1
        return result

    async def handle_webhook(
        self, ctx: SyncContext, payload: dict[str, Any], headers: Mapping[str, str]
    ) -> SyncResult:
        result = SyncResult()
        ext_id = str(payload.get("id", ""))
        with result.guard(ext_id or "?"):
            if not ext_id:
                raise IntegrationError("payload has no id")
            type(self).remote.items[ext_id] = RemoteItem(
                LibraryStatus(payload.get("status", "current")),
                int(payload.get("progress", 0)),
                payload.get("score"),
                ctx.now(),
            )
            ctx.state["last_webhook"] = ext_id
            result.updated += 1
        return result

    async def media_info(self, media: MediaRef) -> MediaInfo | None:
        remote = type(self).remote
        if remote.media_info_hangs:
            await asyncio.sleep(3600)
        if remote.media_info_fails:
            key = self.config.api_key.get_secret_value()
            raise IntegrationError(f"remote exploded using {key}")
        ext_id = media.external_ids.get(PROVIDER)
        if ext_id is None or ext_id not in remote.items:
            return None
        base = self.config.base_url.rstrip("/")
        return MediaInfo(
            status="available",
            summary=f"{media.title} is on the example server",
            links=[MediaLink("Open in Example", f"{base}/items/{ext_id}")],
            units=[UnitState(season_number=0, number=1.0, state="available")],
        )

    async def aclose(self) -> None:
        type(self).remote.closed += 1
