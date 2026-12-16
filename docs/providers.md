# Writing a metadata provider

A *provider* is a source of metadata (AniList, MangaDex, TMDB, ...). Providers only **read and
translate**; deciding which source wins for which field, merging duplicates and writing to
the database is the aggregation layer's job (issue #11).

## The contract

Subclass `lumtracker.providers.MetadataProvider` and implement:

| Member | Purpose |
|---|---|
| `name` | Stable lowercase id (`"anilist"`). Becomes `ExternalId.provider`, so never change it. |
| `display_name` | Name shown in the UI. |
| `capabilities` | `ProviderCapabilities`: media types served, whether it has per-unit data, schedules, images, whether an API key is required, option names. |
| `search(query, media_type, *, limit)` | Free-text search -> `list[SearchResult]`, best first. No match is `[]`, not an error. |
| `get(external_id, media_type)` | Full `MediaDetails`. Unknown id -> `NotFound`. |
| `get_units(external_id, media_type)` | Episodes/chapters/volumes -> `list[UnitInfo]`. Optional; set `has_units=True` if you implement it. |
| `latest_chapter(external_id, media_type)` | Optional. Highest released chapter *number* of a manga -> `LatestChapter` or `None`. Set `capabilities.has_latest_chapter`. See [providers/mangaupdates.md](providers/mangaupdates.md). |
| `aclose()` | Close HTTP clients. |
| `discover(kind, media_type, *, season, year, limit)` | Optional. Seasonal / trending / popular list -> `list[SearchResult]`. Declare the kinds in `capabilities.discovery`. |
| `recommendations(external_id, media_type, *, limit)` | Optional. "Similar works" -> `list[SearchResult]`. Set `capabilities.has_recommendations`. |
| `watch_providers(external_id, media_type, region)` | Optional. Streaming availability -> `WatchAvailability`. Set `capabilities.has_watch_providers`. See [streaming.md](streaming.md). |

Rules:

* **Async only**, never block the event loop.
* **Raise only `ProviderError` subclasses** (`NotFound`, `RateLimited`, `ProviderUnavailable`,
  `ProviderConfigError`, `UnsupportedMediaType`). Never leak `httpx` or JSON errors. Call
  `self.require_support(media_type)` first in each method.
* `external_id` is always a **string**.
* Normalise scores to **0-100**, dates to `date`/aware `datetime`, and map statuses and formats
  onto the enums in `lumtracker.models.enums` (use `OTHER`/`None` rather than guessing).
* Fill `cross_references` (`{"mal": "52991"}`) whenever the API reveals ids at other
  providers; it is what makes cross-provider matching reliable.

Book providers also fill `MediaDetails.subtitle`, `publisher`, `language` and `edition` and put
ISBNs in `cross_references` under `isbn10` / `isbn13`; see
[providers/openlibrary.md](providers/openlibrary.md).

## Optional: discovery

A provider may also feed the Discover page (see [discovery](discovery.md)). Both operations are
optional and default to raising `UnsupportedOperation`:

```python
capabilities = ProviderCapabilities(
    media_types=frozenset({MediaType.ANIME}),
    discovery=frozenset({DiscoveryKind.TRENDING, DiscoveryKind.POPULAR}),  # lists you can build
    has_recommendations=True,
)

async def discover(self, kind, media_type, *, season=None, year=None, limit=20): ...
async def recommendations(self, external_id, media_type, *, limit=20): ...
```

Override `can_discover(kind, media_type)` when a list only exists for some media types (seasons are
anime only). `register_provider` checks that capability flags and overrides agree (a flag without an
implementation, or an implementation without a flag, raises `ValueError`), the same rule the
integrations follow with their `supports_*` flags. Providers without the capability keep working;
they are just never asked. Results are plain `SearchResult`s: the service handles library
exclusion, de-duplication and caching.

## Use the shared HTTP client

`ProviderHttpClient` gives you timeouts, retries with exponential backoff, `Retry-After`
handling, sliding-window rate limiting and response caching, and maps HTTP errors onto
the exceptions above.

```python
from typing import Any, ClassVar, Mapping

import httpx

from lumtracker.models.enums import MediaType
from lumtracker.providers import (
    MediaDetails, MetadataProvider, ProviderCapabilities, ProviderHttpClient,
    RateLimiter, SearchResult, TTLCache, register_provider,
)


@register_provider
class ExampleProvider(MetadataProvider):
    name: ClassVar[str] = "example"
    display_name: ClassVar[str] = "Example"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME}),
    )

    def __init__(
        self,
        options: Mapping[str, Any] | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,  # tests inject a MockTransport
    ) -> None:
        super().__init__(options)
        self._http = ProviderHttpClient(
            self.name,
            base_url="https://api.example.org",
            rate_limiter=RateLimiter(30, 60),  # respect the API's documented limit
            cache=TTLCache(ttl=600),
            transport=transport,
        )

    async def search(self, query, media_type, *, limit=20):
        self.require_support(media_type)
        data = await self._http.get_json("/search", params={"q": query, "limit": limit})
        return [SearchResult(provider=self.name, external_id=str(i["id"]),
                             media_type=media_type, title=i["title"]) for i in data["items"]]

    async def get(self, external_id, media_type): ...

    async def aclose(self) -> None:
        await self._http.aclose()
```

Responses cached by `TTLCache` are skipped, not trusted, while a forced refresh runs
(`bypass_caches()` in `lumtracker.providers.client`, set per task by the refresh job): the
client re-fetches, still honours the rate limiter, and stores the fresh response. A provider
needs to do nothing for this as long as it sends requests through `ProviderHttpClient`.


Make the `transport` constructor argument part of every provider: it is how tests (and only
tests) swap the network for recorded responses.

Built-in sources: [AniList](providers/anilist.md), [Jikan](providers/jikan.md),
[MyAnimeList](providers/mal.md), [MangaDex](providers/mangadex.md),
[MangaUpdates](providers/mangaupdates.md), [TMDB](providers/tmdb.md) and
[Open Library](providers/openlibrary.md) and [Google Books](providers/googlebooks.md) (books).
BoardGameGeek
([providers/bgg.md](providers/bgg.md)) serves board games and is not a metadata provider.
[Steam](providers/steam.md) serves computer games from the Steam store, through the same source
switch but with no media type: it is never asked for media searches or discovery (the Games module
calls it to add games). Its *Test* checks a store search.

**Where sources are switched.** Each user turns a source on or off in *Settings > Sources*
(`/settings/sources`), grouped by the media types it serves (see [ui-settings](ui-settings.md#sources)).
The choice is per user and saved through `PUT /api/sources/{provider}`; the list comes from
`GET /api/sources`, which reports the server's state too: a source the server has disabled (for
example TMDB without `api_key`) shows its reason and cannot be switched on. The Test button calls
`POST /api/sources/{provider}/test`. Which providers exist and their configuration is set on the
server, see [configuration](configuration.md).

## Registering and configuring

Put the module in `backend/src/lumtracker/providers/sources/` and decorate the class with
`@register_provider`. Every module in that package is imported at startup
(`load_builtin_providers()`), so nothing else needs editing; a module that fails to import is
logged and skipped rather than stopping the app.
Installations configure instances in `<data_dir>/config.toml` or via environment variables:

```toml
[providers.tmdb]
enabled  = true
priority = 10          # lower wins when merging
api_key  = "..."       # any extra key is passed to the provider as an option
```

```sh
LUMTRACKER_PROVIDERS__TMDB__API_KEY=...
LUMTRACKER_PROVIDERS__ANILIST__ENABLED=false
```

A provider with `requires_api_key=True` and no key is reported as disabled (with the reason)
instead of crashing startup. `GET /api/providers` lists every provider, its capabilities and
state; secret option values are never returned. The credential is `api_key` unless the
capabilities set `credential_option` (MyAnimeList uses `client_id`, see
[providers/mal.md](providers/mal.md)); `default_priority` sets the merge priority used when the
configuration gives none.

## Testing: the contract suite

Never hit the live network in tests. Record real responses once, replay them through an
`httpx.MockTransport`, and subclass the shared contract:

```python
from provider_contract import ProviderContract, Sample

class TestExampleContract(ProviderContract):
    samples = [Sample(MediaType.ANIME, "frieren", known_id="154587", unknown_id="0")]

    @pytest.fixture
    def provider(self) -> MetadataProvider:
        return ExampleProvider(transport=fixture_transport())
```

The contract checks identity, search shape and `limit`, empty results, details and cross
references, `NotFound`, unit consistency with `has_units`, unsupported-media handling and
idempotent `aclose`. Add provider-specific tests for the mapping of statuses, formats, dates
and error responses. See `tests/fakes.py` and `tests/test_provider_contract_fake.py`.
