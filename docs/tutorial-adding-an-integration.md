# Tutorial: adding an integration, step by step (Jellyfin)

This walks you through building a real connector from an empty file, using **Jellyfin** as the
example: it syncs which movies and episodes a user has watched, in both directions, and puts a
"Play in Jellyfin" link on the media page. Every step says what to do, shows the code, and tells
you how to check that it worked before you move on.

The finished code is tested and lives in two files you can open next to this page:

* [`docs/examples/jellyfin_tutorial.py`](examples/jellyfin_tutorial.py): the connector (about 200 lines)
* [`backend/tests/test_example_jellyfin_tutorial.py`](../backend/tests/test_example_jellyfin_tutorial.py): its tests

> It is registered as `jellyfin_tutorial` so it cannot clash with the shipped `jellyfin`
> connector, and it lives in `docs/examples/` so it never appears in the UI. For your own
> connector you put the file in `backend/src/lumtracker/integrations/connectors/` (step 1) and
> use your own id. The shipped connector, [`connectors/jellyfin.py`](../backend/src/lumtracker/integrations/connectors/jellyfin.py),
> is this tutorial plus extras (library selection, multi-episode files, a public URL, richer
> validation); read it afterwards.

For the reference material behind each step, see [writing-an-integration.md](writing-an-integration.md).
Users of existing connectors want [integrations.md](integrations.md) instead.

## Before you start

You need a working development setup (`make install`, see [contributing.md](contributing.md))
and ideally access to a real instance of the service so you can try it in step 11. No real server
is needed for steps 1 to 10; the tests use a fake one.

### What you are building, in one picture

```
 Jellyfin server  <--HTTP-->  your connector  <--engine-->  LumTracker library
   (the remote)               (this tutorial)    (shared)      (movies, episodes, progress)
```

The framework (the *engine*) already handles the hard parts: storing and encrypting the
settings, the settings form, the schedule, locks so two syncs never overlap, the conflict policy
the administrator chose, the sync log and the webhook endpoint. Your connector only **talks to
the remote and translates**. For a *media server* like Jellyfin or Plex there is even a shared
helper module, `lumtracker.integrations.mediaserver`, that does the matching of server items to
your library and the per-episode reconciliation. You provide four small things:

| You write | Answers the question |
|---|---|
| `works()` | "Which movies and series does the server have?" |
| `units(work)` | "Which episodes does this series have, and which are watched?" |
| `push(unit, played)` | "Mark this episode watched or unwatched on the server." |
| `test_connection()` | "Is the address, key and user correct?" |

If your service is not a media server (a download manager like Sonarr, say) you implement
`sync_in`/`sync_out` yourself; the [reference](writing-an-integration.md#worked-example) shows how.

### Step 0: learn the remote API first

Before writing code, answer four questions from the service's API documentation. Write the
answers down; the rest of the tutorial just turns them into code.

| Question | Jellyfin's answer |
|---|---|
| How do I authenticate? | An API key (Dashboard > API Keys) sent in the `Authorization: MediaBrowser Token="<key>"` header. |
| How do I list the items and their watch state? | `GET /Users/{userId}/Items?IncludeItemTypes=Movie,Series&EnableUserData=true`, paged with `StartIndex`/`Limit`. `UserData.Played` is the watch state. |
| How do I list a series' episodes? | `GET /Shows/{seriesId}/Episodes?userId=...`. Each has `ParentIndexNumber` (season) and `IndexNumber` (episode). |
| How do I change watch state? | `POST /Users/{userId}/PlayedItems/{itemId}` marks played, `DELETE` marks unplayed. |

Two more things decide how matching works: which **ids** the service stores for each work
(Jellyfin keeps `ProviderIds` such as `Tvdb`, `Tmdb`, `Imdb`), and what it uses as a **stable
item id** (a GUID). LumTracker matches on those ids first, then on title and year, and never
guesses when two entries fit.

## Step 1: create the module

Create `backend/src/lumtracker/integrations/connectors/jellyfin.py` (for the tutorial, the file is
`docs/examples/jellyfin_tutorial.py`). Every module in `connectors/` is imported at startup, and
one that fails to import is logged and skipped, so you never edit a central list.

Start with the imports and the **config model**: the settings an administrator fills in.

```python
from pydantic import Field, SecretStr, field_validator

from lumtracker.integrations.mediaserver import validate_http_url
from lumtracker.integrations.schema import IntegrationConfig


class JellyfinTutorialConfig(IntegrationConfig):
    """What an administrator fills in. Each field becomes a form input."""

    base_url: str = Field(title="Server URL", description="e.g. http://nas:8096")
    api_key: SecretStr = Field(title="API key", description="Dashboard > API Keys")
    user_id: str = Field(title="Jellyfin user ID", description="Whose watch state to sync")
    page_size: int = Field(default=200, ge=50, le=500, title="Page size")

    @field_validator("base_url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        return validate_http_url(value)
```

Things to notice:

* **There is no UI code.** The settings form is generated from this class: `title` and
  `description` become the label and help text, `ge`/`le` become input limits, a `Literal`
  becomes a drop-down.
* **Secrets are `SecretStr`.** Any such field is encrypted at rest, write-only in the API and
  scrubbed from logs and error messages. Never make a credential a plain `str`.
* Validate early. `validate_http_url` rejects `ftp://`, URLs with embedded passwords or query
  strings, and normalises a trailing slash, so bad input is caught in the form, not mid-sync.

## Step 2: the class skeleton and registration

Add the connector class. At this point it does nothing useful yet, but it already registers.

```python
from typing import ClassVar

from lumtracker.integrations.base import Capabilities, ConnectionStatus, Integration
from lumtracker.integrations.registry import register_integration
from lumtracker.models import ProgressSource


@register_integration
class JellyfinTutorialIntegration(Integration[JellyfinTutorialConfig]):
    id: ClassVar[str] = "jellyfin_tutorial"          # stored in the database: never change it
    name: ClassVar[str] = "Jellyfin (tutorial)"       # shown in the UI
    description: ClassVar[str] = "Tutorial connector: watch state, webhook and media page link."
    config_model: ClassVar[type[IntegrationConfig]] = JellyfinTutorialConfig
    capabilities: ClassVar[Capabilities] = Capabilities(
        supports_in=True, supports_out=True, supports_webhook=True, supports_media_info=True
    )
    source: ProgressSource = ProgressSource.JELLYFIN   # tags the progress rows this creates
```

`capabilities` is a promise to the framework: each `True` flag needs the matching method
(`sync_in`, `sync_out`, `handle_webhook`, `media_info`), and each implemented method needs its
flag. `@register_integration` checks this when the module is imported, so a mismatch fails
immediately with a clear message instead of at 3 a.m. during a sync.

> **Check it.** `cd backend && uv run python -c "import lumtracker.integrations.connectors.jellyfin"`
> should fail with *declares sync_in support but does not implement it*. That is the registry
> working. Keep going; the next steps implement every method.

## Step 3: connect and test the connection

An instance of your class is created **per run** from the stored settings, so `__init__` must be
cheap. Build the HTTP client there, and accept a `transport` argument so tests can replace the
network.

```python
import httpx
from lumtracker.integrations.errors import IntegrationError
from lumtracker.integrations.mediaserver import MediaServerClient


def __init__(self, config, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
    super().__init__(config)
    token = config.api_key.get_secret_value()   # read the secret only where you send it
    self._client = MediaServerClient(
        config.base_url,
        {"Authorization": f'MediaBrowser Token="{token}"', "Accept": "application/json"},
        timeout_seconds=20,
        service="Jellyfin",
        transport=transport,
    )

async def test_connection(self) -> ConnectionStatus:
    public = await self._client.request("GET", "/System/Info/Public")
    if not isinstance(public, dict):
        raise IntegrationError("that address does not look like a Jellyfin server")
    user = await self._client.request("GET", f"/Users/{self.config.user_id}")
    name = str(user.get("Name", "?")) if isinstance(user, dict) else "?"
    return ConnectionStatus(
        True, "Connected to Jellyfin", {"version": str(public.get("Version")), "user": name}
    )

async def aclose(self) -> None:
    await self._client.aclose()
```

`MediaServerClient` is a small `httpx` wrapper that does the safe things for you: timeouts, **no
redirects**, and error messages that never include URLs or credentials. A 401 becomes "rejected
the credentials", a 404 `NotFound`, a timeout "did not answer in time". Raise `IntegrationError`
with a message an administrator can act on; the framework redacts it and shows it in the UI.

Why two requests? `/System/Info/Public` needs no key, so it only proves the address. Fetching
the user proves the **key and user id** too. A good `test_connection` is read-only and checks
every setting the user typed.

## Step 4: read what the server has

`works()` yields every movie and series, `units()` lists the episodes of one series. Both
translate Jellyfin's JSON into two small dataclasses.

```python
from lumtracker.integrations.mediaserver import (
    RemoteUnit, RemoteWork, paginate, parse_datetime,
)


async def works(self, result: SyncResult) -> AsyncIterator[RemoteWork]:
    async def fetch(start: int, size: int) -> tuple[list[dict[str, Any]], int | None]:
        data = await self._client.request(
            "GET", f"/Users/{self.config.user_id}/Items",
            {"Recursive": "true", "IncludeItemTypes": "Movie,Series",
             "Fields": "ProviderIds,ProductionYear", "EnableUserData": "true",
             "StartIndex": start, "Limit": size},
        )
        return _items(data)

    async for item in paginate(
        fetch, page_size=self.config.page_size, label="Jellyfin items", result=result
    ):
        work = self._work(item)
        if work is not None:
            yield work
```

`paginate` calls your `fetch(start, size)` until the listing is exhausted and stops at a safety
limit, so a huge server cannot run away. `_work` converts one item (see the full file for
`_work`, `units` and the small `_items` helper that validates the response shape):

* `RemoteWork(kind="movie" | "series", remote_id, title, year, ids)`: `ids` is a dict of
  lowercase provider names (`tvdb`, `tmdb`, `imdb`) to ids. This is what makes matching exact.
* `RemoteUnit(remote_id, season, number, played, played_at)`: one episode. A movie is a single
  unit with season `0` and number `1.0`, and is filled in directly so no second request is needed.
  For series leave `work.units` as `None`; `units()` is called lazily, and only for series that
  matched something in your library.

**Be defensive about the remote's data.** Servers return odd things: missing fields, `null`,
items of unknown types. Skip what you cannot understand (`_work` returns `None`) rather than
raising; raise `IntegrationError` only for problems that make the whole response unusable.

## Step 5: write watch state back

```python
async def push(self, unit: RemoteUnit, played: bool) -> None:
    path = f"/Users/{self.config.user_id}/PlayedItems/{quote(unit.remote_id)}"
    await self._client.request("POST" if played else "DELETE", path)
```

`run_sync` calls this once per episode that changed in LumTracker. If one call fails the others
still run, and the failure is counted and logged for that episode only.

## Step 6: the operations the engine calls

Hand your three building blocks to the shared runner:

```python
from lumtracker.integrations.mediaserver import run_sync


async def sync_in(self, ctx: SyncContext) -> SyncResult:
    return await run_sync(self, ctx, do_in=True, do_out=False)

async def sync_out(self, ctx: SyncContext) -> SyncResult:
    return await run_sync(self, ctx, do_in=False, do_out=True)
```

What `run_sync` does for you, so you do not have to: it loads the user's library once, matches
each server work to a library entry (ids first, then title and year, never guessing), reconciles
each episode under the administrator's **conflict policy**, writes progress through the library
service so statuses stay consistent, and returns a `SyncResult` of counts. Works that are not in
the user's library are ignored: **a connector never creates media**, which also means matching
can never produce duplicates.

## Step 7: write the tests

No test may touch the real network. Back the client with `httpx.MockTransport` and a small fake
server. The test file starts with a fake:

```python
class FakeJellyfin:
    """The smallest fake server that answers what the connector asks."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/System/Info/Public":
            return httpx.Response(200, json={"Version": "10.9.11"})
        if f'Token="{KEY}"' not in request.headers.get("authorization", ""):
            return httpx.Response(401)
        ...  # /Users/{id}, /Users/{id}/Items, /Shows/s1/Episodes, PlayedItems


def make(fake, key=KEY):
    config = JellyfinTutorialConfig(base_url=SERVER, api_key=key, user_id=UID)
    return JellyfinTutorialIntegration(config, transport=httpx.MockTransport(fake))
```

Then get a lot of checking for free from the **contract test**:

```python
class TestTutorialContract(IntegrationContract):
    @pytest.fixture
    def integration(self, fake):
        return make(fake)

    @pytest.fixture
    def broken_integration(self, fake):
        return make(fake, key="wrong-key-xyz")   # same server, wrong credentials
```

It verifies the declaration, that the settings form can be generated, that credentials are
secret fields and never appear in `repr`, that a failing connection test reports an error without
leaking the key, that unsupported operations raise `NotSupported`, and that `aclose` can be
called twice.

Then test the behaviour with the `env` fixture, a freshly migrated database with one user, and its
helpers: `env.seed(...)` creates a work in the library, `env.mark(...)` marks episodes watched,
`env.watched(...)` reads progress back, `env.ctx()` builds a run context.

```python
async def test_sync_in_imports_watched_episodes_and_movie(env, fake):
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 3})
    _, movie = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    result = await make(fake).sync_in(env.ctx())
    assert result.failed == 0
    assert await env.watched(show) == {(1, 1.0)}      # episode 1 was played on the server
    assert await env.watched(movie) == {(0, 1.0)}


async def test_sync_out_pushes_what_was_watched_in_lumtracker(env, fake):
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 3})
    await env.mark(show, [(1, 2.0)])
    await make(fake).sync_out(env.ctx())
    assert ("POST", "e2") in fake.pushed
```

> **Check it.** From `backend/`: `uv run pytest tests/test_example_jellyfin_tutorial.py -v`.
> Everything should pass. Run it after each step if you build along: failures point at the
> step you just did.

## Step 8 (optional): webhooks, for instant updates

Polling on an interval is always the fallback, but a webhook makes a watch show up in LumTracker
within seconds. Declare `supports_webhook=True` (already done in step 2) and implement
`handle_webhook`. The framework authenticates the request with a per-instance secret before your
code runs; your job is to turn the event into a change.

```python
async def handle_webhook(self, ctx, payload, headers) -> SyncResult:
    result = SyncResult()
    item_id = payload.get("ItemId")
    with result.guard(str(item_id or "?")):
        if not isinstance(item_id, str) or not item_id:
            raise IntegrationError("webhook payload has no ItemId")
        # Trust only the id; read the real state back from the server.
        item = await self._client.request(
            "GET", f"/Users/{self.config.user_id}/Items/{quote(item_id)}",
            {"EnableUserData": "true"},
        )
        work = self._work(item) if isinstance(item, dict) else None
        if work is None:
            result.skipped += 1
        else:
            result.merge(await sync_single(self, ctx, work))
    return result
```

**The important habit:** never trust the payload's *contents*, only an id from it, then read the
authoritative state from the server. A forged or stale event then cannot set anything wrong.
`result.guard(...)` turns an exception into a recorded failure instead of crashing the request.
The administrator points the Jellyfin Webhook plugin at LumTracker (see
[integrations/jellyfin.md](integrations/jellyfin.md)); the URL and secret come from the
instance's settings.

## Step 9 (optional): a link on the media page

`media_info` runs when someone opens a movie or series page, for each enabled instance, and must
be quick and read-only. Return `None` when the server does not have the item.

```python
async def media_info(self, media: MediaRef) -> MediaInfo | None:
    tmdb = media.external_ids.get("tmdb")       # every id LumTracker knows for this item
    if tmdb is None:
        return None
    data = await self._client.request(
        "GET", f"/Users/{self.config.user_id}/Items",
        {"Recursive": "true", "AnyProviderIdEquals": f"tmdb.{tmdb}", "Limit": 1},
    )
    items = _items(data)[0]
    if not items:
        return None
    url = f"{self.config.base_url}/web/index.html#!/details?id={quote(str(items[0]['Id']))}"
    return MediaInfo("available", "On Jellyfin", [MediaLink("Play in Jellyfin", url)])
```

It appears automatically in the "Connected services" panel. Failures show as "could not reach
it" for your instance only. See [writing-an-integration.md](writing-an-integration.md#showing-links-and-availability-on-the-media-page)
for per-episode availability.

## Step 10: run the full checks

```sh
make check            # ruff, strict mypy, all backend tests and the coverage floor
```

Nothing else to wire up: no router, no migration, no frontend code. The new connector is part of
the integration list at the next start.

## Step 11: try it against a real server

1. Start the backend with `cd backend && uv run python -m lumtracker` and, for the web UI, `make dev-frontend` in a second terminal
   (or build the container, see [docker.md](docker.md)). Sign in as an administrator.
2. Open *Settings > Integrations* in the app and choose *Add integration*, then pick your connector. The form is generated from
   your config model; fill it in. Press **Test connection**.
3. Add a movie or series that is on your server to your library, then press **Run now**. Open the
   sync log: it lists created/updated/skipped counts and any per-item errors.
4. Mark an episode watched on the server, run again, and check it appears in LumTracker. Then do
   the reverse with direction *both*.
5. Open the media page: your link should be under *Connected services*.

### When something goes wrong

| Symptom | Likely cause |
|---|---|
| The connector is missing from *Add integration* | Its module failed to import; the log has the reason (`integration module ... failed`). Or the file is not in `connectors/`. |
| Import fails with *declares X support but does not implement it* | A capability flag without the method, or the reverse. |
| *Test connection* says "rejected the credentials" | Wrong key, or a proxy in front of the server strips the `Authorization` header. |
| *Test connection* says "answered with a redirect" | Use the final address (https, correct port); redirects are deliberately not followed. |
| A run reports many "unmatched" works | The server has no provider ids for them, or the library entries lack the matching `tvdb`/`tmdb`/`imdb` id. Fix the metadata on the server first. |
| Everything is "skipped" | The works are not in your LumTracker library; connectors never create media. Add them first. |
| One episode keeps failing | Look at its error in the sync log; the rest of the run is unaffected by design. |

## Step 12: finish

* Add the connector to [integrations.md](integrations.md) and give it a page in
  `docs/integrations/` (copy [jellyfin.md](integrations/jellyfin.md): setup steps in the remote's
  own UI, each setting, what syncs, limits).
* Add a line under *Unreleased* in `CHANGELOG.md`.
* Walk through the checklist at the end of [writing-an-integration.md](writing-an-integration.md#checklist).

## Where to go from here

* **Plex** ([`connectors/plex.py`](../backend/src/lumtracker/integrations/connectors/plex.py))
  is the same pattern with a different API (a token header, a machine id for deep links) plus a
  helper for Plex's PIN sign-in flow (`lumtracker.integrations.plexauth`).
* **Sonarr/Radarr** ([`connectors/sonarr.py`](../backend/src/lumtracker/integrations/connectors/sonarr.py))
  are not media servers, so they implement `sync_in`/`sync_out` directly. They are the better
  model for connectors that *create* library entries (through `ctx.aggregation`) or add items
  on the remote.
* Conflict policies, state and the run context are explained in
  [writing-an-integration.md](writing-an-integration.md).
