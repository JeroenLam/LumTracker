# Writing an integration

An *integration* (connector) links LumTracker to an external system. The framework in
`lumtracker.integrations` does everything around it: storing and encrypting settings, running
syncs on a schedule, locking, conflict policy, logging, webhooks, the admin API and the
settings UI. A connector only talks to the remote system and translates. Users: see
[integrations.md](integrations.md). **New to this? Follow the
[step-by-step Jellyfin tutorial](tutorial-adding-an-integration.md) first**; this page is the reference. Mirrors the [provider](providers.md) plugin pattern.

## The five steps

1. Write a **config model** (`IntegrationConfig`); secrets are `SecretStr` fields.
2. Subclass **`Integration`**, declare id/name/description/`config_model`/`capabilities`.
3. Implement `test_connection()` and the operations you declared (`sync_in`, `sync_out`,
   `handle_webhook`).
4. Put the module in `backend/src/lumtracker/integrations/connectors/` and decorate the class
   with `@register_integration`. Nothing else needs editing (modules there are imported at
   startup; one that fails to import is logged and skipped).
5. Test with `tests/integration_contract.py` plus your own tests (no real network).

The frontend settings form is generated from your config model; no UI code is needed.

## The contract

| Member | Purpose |
| --- | --- |
| `id` | Stable lowercase id (`"sonarr"`), stored in the database. Never change it. |
| `name`, `description` | Shown in the UI. |
| `config_model` | `IntegrationConfig` subclass. Field `title`/`description` become form labels and help; `ge`/`le` become input limits; `Literal`/enum fields become selects. |
| `capabilities` | `Capabilities(supports_in, supports_out, supports_webhook)`. Registration fails if a flag has no matching method, or a method has no flag. |
| `test_connection()` | `-> ConnectionStatus(ok, message, details)`. Read-only. Return `ok=False` or raise for failures. |
| `sync_in(ctx)` | Remote -> LumTracker. `-> SyncResult`. |
| `sync_out(ctx)` | LumTracker -> remote. `-> SyncResult`. |
| `handle_webhook(ctx, payload, headers)` | One event from the remote (decoded JSON object, lowercase headers without credentials). `-> SyncResult`. |
| `aclose()` | Close clients; called after every run; idempotent. |

A connector object is built **per run** from the stored settings (`self.config` is the
validated config model with secrets decrypted). Keep `__init__` cheap. Accept a
`transport: httpx.AsyncBaseTransport | None = None` keyword so tests can swap the network.

### Configuration and secrets

```python
class SonarrConfig(IntegrationConfig):
    base_url: str = Field(title="Server URL", description="e.g. http://nas:8989")
    api_key: SecretStr = Field(title="API key")           # secret: any SecretStr field
    timeout_seconds: int = Field(default=20, ge=1, le=120)
```

Every `SecretStr` (or `SecretStr | None`) field is a secret: encrypted at rest, write-only in
the API, redacted from logs, error text and the sync log. Read it with
`self.config.api_key.get_secret_value()` at the moment you send it and nowhere else. Unknown
keys are rejected. Do not put secrets in `ctx.state` (it is stored unencrypted) or in
messages; redaction is a safety net, not a reason to be careless.

### The run context

`SyncContext` (`ctx`) carries:

* `user_id`: whose library to sync; `instance_id`, `instance_name`, `trigger`
  (`manual`/`schedule`/`webhook`), `direction`, `conflict_policy`.
* `ctx.session()`: an async context manager giving a database transaction that **commits on
  success and rolls back if the block raises**. Use one per item.
* `ctx.state`: a JSON dict persisted between runs (cursors, "last seen" ids), saved when the
  run ends.
* `ctx.resolve(local, remote)`: conflict resolution under the instance's policy.
* `ctx.aggregation`: the `AggregationService`, to fetch and store metadata for items the
  remote has but LumTracker does not (use the library service in `lumtracker.library.service`
  to add or edit entries, so status/progress rules stay coherent).
* `ctx.now()`: the clock (a fake in tests).

### Results and errors

Return a `SyncResult` with counts per **item**: `created`, `updated`, `skipped`, `conflicts`
and `failed` (plus an `errors` list). Isolate each item so one bad item does not stop the run:

```python
for show in shows:
    with result.guard(show.title):      # records failures, continues the loop
        ...
```

* Item-level problem: raise inside `guard` (or `result.add_error(item, message)`). The run ends
  `partial`.
* Whole-run problem (remote down, bad credentials): raise `IntegrationError("message")`; the
  run ends `failed`. In `direction="both"` a failed `sync_in` skips `sync_out`.
* Any other exception is also caught and reported as `ExceptionType: message`.
* Raise `IntegrationError` subclasses with messages meant for an administrator; messages are
  redacted and trimmed before storage.

### Conflicts

Wrap both sides' values in `ItemState(status, progress, score, updated_at)` (score on
LumTracker's 0-100 scale; `None` for anything the side does not track) and ask:

```python
res = ctx.resolve(local_state, remote_state)   # or resolve_conflict(a, b, policy)
if res.winner is Winner.REMOTE:  ...apply res.state in LumTracker...
elif res.winner is Winner.LOCAL: ...push res.state to the remote...
# Winner.NONE: they agree. res.conflict is True when a policy had to decide: count it.
```

Items that exist on one side only return that side as the winner without a conflict.
Semantics: [integrations.md](integrations.md#conflict-policies). Respect the direction: on
`sync_in` only act on `Winner.REMOTE`, on `sync_out` only on `Winner.LOCAL`.

### Matching items

Identify items through `ExternalId(provider=<your id>, external_id=...)`; the pair is unique,
so a remote work resolves to exactly one local item (see
[architecture](architecture.md#design-decisions)). Record `ProgressSource` values for per-unit
progress your connector creates (`UnitProgress.source`).

### Showing links and availability on the media page

Declare `supports_media_info=True` and implement `media_info`. It is called when someone opens
a media item (for every enabled instance of your connector, concurrently, with an 8 s
timeout) and must be read-only and quick:

```python
async def media_info(self, media: MediaRef) -> MediaInfo | None:
    remote_id = media.external_ids.get("tvdb")   # provider -> id for everything we know
    if remote_id is None:
        return None                               # "not here": the panel just omits you
    show = await self._get_show(remote_id)
    return MediaInfo(
        status="partial",                         # available|partial|downloading|monitored|missing|unknown
        summary="9 of 12 episodes downloaded",
        links=[MediaLink("Open in Sonarr", f"{self.config.base_url}/series/{show.slug}")],
        units=[UnitState(season_number=1, number=1, state="available")],  # optional per-episode
    )
```

Return `None` when the remote does not know the item. If you raise, the media page shows
"Could not reach it" for your instance with a redacted message; other connectors are
unaffected. Only `http(s)` links are rendered. The endpoint is
`GET /api/media/{id}/integrations` and is available to every signed-in user, so only return
links that every user of this installation may see.

### Searching on a new release

Declare `supports_search=True` and implement `search_units(media, units)` so
[automation rules](automation.md) can ask the remote to look for new episodes. Return how
many searches you queued (`0` when you do not handle this media type), and raise an
`IntegrationError` when the remote refuses or does not know the item. Called with a 20 s
timeout; failures are recorded, never retried.

## Worked example

A complete connector for a made-up "Shelf" service that lists items with a status and
progress, over HTTP. It is the pattern the in-tree reference connector
(`lumtracker/integrations/testing.py`, used by the framework's own tests) follows.

```python
# backend/src/lumtracker/integrations/connectors/shelf.py
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, ClassVar

import httpx
from pydantic import Field, SecretStr
from sqlalchemy import select

from lumtracker.integrations import (
    Capabilities, ConnectionStatus, Integration, IntegrationConfig, IntegrationError,
    ItemState, SyncContext, SyncResult, Winner, register_integration,
)
from lumtracker.library.service import apply_changes
from lumtracker.models import ExternalId, LibraryEntry, LibraryStatus


class ShelfConfig(IntegrationConfig):
    base_url: str = Field(title="Server URL", description="e.g. http://shelf.local:8080")
    api_key: SecretStr = Field(title="API key")
    page_size: int = Field(default=100, ge=10, le=500)


@register_integration
class ShelfIntegration(Integration[ShelfConfig]):
    id: ClassVar[str] = "shelf"
    name: ClassVar[str] = "Shelf"
    description: ClassVar[str] = "Sync status and progress with a Shelf server."
    config_model: ClassVar[type[IntegrationConfig]] = ShelfConfig
    capabilities: ClassVar[Capabilities] = Capabilities(
        supports_in=True, supports_out=True, supports_webhook=True
    )

    def __init__(
        self, config: ShelfConfig, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        super().__init__(config)
        self._http = httpx.AsyncClient(
            base_url=config.base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {config.api_key.get_secret_value()}"},
            timeout=20,
            transport=transport,
        )

    async def _get(self, path: str, **params: Any) -> Any:
        try:
            r = await self._http.get(path, params=params)
        except httpx.HTTPError as exc:
            raise IntegrationError(f"cannot reach the server ({type(exc).__name__})") from None
        if r.status_code in (401, 403):
            raise IntegrationError("the server rejected the API key")
        r.raise_for_status()
        return r.json()

    async def test_connection(self) -> ConnectionStatus:
        info = await self._get("/api/v1/status")
        return ConnectionStatus(True, "Connected", {"version": str(info["version"])})

    # -- remote -> LumTracker ------------------------------------------------------
    async def sync_in(self, ctx: SyncContext) -> SyncResult:
        result = SyncResult()
        for item in await self._get("/api/v1/items", limit=self.config.page_size):
            with result.guard(item["title"]):           # one bad item never stops the run
                async with ctx.session() as session:    # one transaction per item
                    entry = await session.scalar(
                        select(LibraryEntry)
                        .join(ExternalId, ExternalId.media_id == LibraryEntry.media_id)
                        .where(
                            LibraryEntry.user_id == ctx.user_id,
                            ExternalId.provider == self.id,
                            ExternalId.external_id == str(item["id"]),
                        )
                    )
                    if entry is None:
                        result.skipped += 1             # (a real connector may add it here)
                        continue
                    remote = ItemState(
                        LibraryStatus(item["status"]), item["progress"], None,
                        datetime.fromisoformat(item["updated"]),
                    )
                    local = ItemState(entry.status, entry.progress, None, entry.updated_at)
                    res = ctx.resolve(local, remote)
                    result.conflicts += int(res.conflict)
                    if res.winner is Winner.REMOTE:
                        apply_changes(entry, entry.media,
                                      {"status": remote.status, "progress": remote.progress})
                        result.updated += 1
                    else:
                        result.skipped += 1
        return result

    # -- LumTracker -> remote ------------------------------------------------------
    async def sync_out(self, ctx: SyncContext) -> SyncResult:
        result = SyncResult()
        ...  # mirror image: build ItemStates, act only on Winner.LOCAL, PUT to the remote
        return result

    # -- remote pushes an event ----------------------------------------------------
    async def handle_webhook(
        self, ctx: SyncContext, payload: dict[str, Any], headers: Mapping[str, str]
    ) -> SyncResult:
        result = SyncResult()
        with result.guard(str(payload.get("id", "?"))):
            ...  # apply the single changed item exactly like sync_in does
        return result

    async def aclose(self) -> None:
        await self._http.aclose()
```

Testing it (never the real network): back the client with `httpx.MockTransport`, and reuse the
contract.

```python
# backend/tests/test_integration_shelf.py
import httpx, pytest
from integration_contract import IntegrationContract
from lumtracker.integrations.connectors.shelf import ShelfConfig, ShelfIntegration


def handler(request: httpx.Request) -> httpx.Response:
    if request.headers["authorization"] != "Bearer good-key":
        return httpx.Response(401)
    if request.url.path == "/api/v1/status":
        return httpx.Response(200, json={"version": "1.2"})
    return httpx.Response(200, json=[])


def make(key: str) -> ShelfIntegration:
    cfg = ShelfConfig(base_url="http://shelf.test", api_key=key)  # type: ignore[arg-type]
    return ShelfIntegration(cfg, transport=httpx.MockTransport(handler))


class TestShelfContract(IntegrationContract):
    @pytest.fixture
    def integration(self) -> ShelfIntegration:
        return make("good-key")

    @pytest.fixture
    def broken_integration(self) -> ShelfIntegration:
        return make("bad-key")
```

`IntegrationContract` checks the declaration (ids, capabilities vs implemented methods),
that the config form can be generated, that credentials are `SecretStr`, that `repr` hides
secrets, that `test_connection` reports success and failure without leaking secrets, that
unsupported operations raise `NotSupported`, that results are consistent and JSON-safe state,
and that `aclose` is idempotent. Add tests for your sync logic using the helpers in
`integration_contract.py` (`make_session_factory`, `make_context`) or the engine tests'
pattern in `test_integrations_engine.py`.

## What the engine guarantees you

* Settings are validated, secrets decrypted only for the run; the connector is closed after it.
* One run per instance at a time (also against webhooks); a timeout cancels a hung run.
* Item errors you record, and any exception you let escape, become the run's `partial` /
  `failed` status with redacted text in the sync log and `last_error`.
* `ctx.state` changes are saved; an `IntegrationSyncFinished` event is published.

## Checklist

- [ ] `id` is lowercase and final; `name`/`description` are written for users.
- [ ] Secrets are `SecretStr`; nothing secret in messages, logs or `ctx.state`.
- [ ] Async only; use `httpx` with timeouts; map HTTP/JSON failures to `IntegrationError`.
- [ ] Each item isolated with `result.guard`; one transaction per item via `ctx.session()`.
- [ ] Conflicts via `ctx.resolve`; direction respected; items matched through `ExternalId`.
- [ ] Contract tests pass; no real network in tests.
- [ ] Mention the connector in `CHANGELOG.md` and `docs/integrations.md`.
