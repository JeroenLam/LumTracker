# Discovery

Discovery answers "what should I look at next?" without a search query: the seasonal anime
chart, trending and popular lists, and works similar to one you like. It is exposed as
`GET /api/discover`, a Discover page and a "Similar works" block on the media page.

Code: `lumtracker.discovery` (service + router) and the optional provider capability described in
[providers.md](providers.md).

## Provider capability

| Declaration | Method | Meaning |
|---|---|---|
| `capabilities.discovery` (a set of `DiscoveryKind`: `seasonal`, `trending`, `popular`) | `discover(kind, media_type, *, season, year, limit)` | A ranked list without a query. |
| `capabilities.has_recommendations` | `recommendations(external_id, media_type, *, limit)` | Works similar to one the provider knows. |

`can_discover(kind, media_type)` refines the declaration per media type. Both methods default to
raising `UnsupportedOperation`, and registration fails when a flag and an override disagree.
A provider without the capability keeps working for search and details; it is not asked.

| Provider | seasonal | trending | popular | recommendations |
|---|---|---|---|---|
| AniList | anime | anime, manga | anime, manga | anime, manga |
| Jikan | anime | anime, manga | anime, manga | anime, manga |
| MyAnimeList (`mal`) | anime | anime | anime, manga | anime, manga |
| TMDB | - | movie, series | movie, series | movie, series |
| MangaDex | - | - | - | - |

## `GET /api/discover`

| Query | Meaning |
|---|---|
| `kind` (required) | `seasonal`, `trending`, `popular` or `because` |
| `type` | Restrict to one media type (not used by `because`, which follows the source work) |
| `module` | `watch`, `read` or `games`: only that module's media types (for `because`: nothing is asked when the source work is outside it). See [Module-scoped APIs](modules.md#module-scoped-apis) |
| `season`, `year` | `seasonal` only; default: the current season and year |
| `entry_id` or `media_id` | `because` only; exactly one of them. `entry_id` is one of *your* library entries. |
| `limit` | 1-50 (default 20) |

The response has `kind`, `season`/`year` (seasonal), `because` (`{media_id, title, media_type}` for
`because`), `results` (the same shape as search results, with `sources`, `media_id`,
`in_library`) and `providers` (one `ok`/`failed`/`timed_out` entry per provider that was asked,
exactly like [search](search.md); sources the user turned off in
[Settings](sources.md) are skipped and listed as `disabled`, and `message` explains an empty list
when every capable source is off). Status codes: `404` unknown entry/media for `because`, `422`
for missing/combined/misplaced parameters.

## What is filtered out

Lists never contain:

1. works in the user's library (matched through stored external ids, including cross
   references such as `mal`),
2. works in the same franchise as a tracked work (the connected component of stored relations,
   see [franchise.md](franchise.md), uncapped), so an untracked sequel of something you watch is
   not "discovered",
3. for `because`, the source work and its franchise,
4. works LumTracker has no id mapping for but whose normalised title matches a tracked title or
   alias of the same media type (safety net; it cannot catch differently-titled editions).

A franchise relation LumTracker has never fetched (the work was never opened) is unknown to the
filter, so such a sequel can still show up until its relations are stored.

Hits describing the same work at several providers are grouped with the aggregation matcher (the
same code as search); `sources` lists every provider that returned it.

## Failure handling and caching

Providers run in parallel, each bounded by `aggregation.provider_timeout`; a provider that
fails or is slow only turns its own `providers` entry into `failed`/`timed_out` and the rest of
the list is still returned. Providers are asked for up to twice the page size (max 50) because
filtering removes hits. Successful per-provider lists are cached in memory for
`aggregation.discovery_cache_seconds` (default 900, `0` disables); failures are never cached. The
library filtering runs on every request, so adding a work removes it from the next response at
once. Providers keep their own HTTP caches too (Jikan one hour for lists).

## Frontend

See [ui-discover.md](ui-discover.md).

## Testing

Provider mapping is tested against hand-written fixtures (the sandbox has no network access; see
the provider pages); the service and API against scripted fake providers
(`tests/test_discovery.py`): exclusion, deduplication, partial failure, timeouts, unsupported
providers and cache behaviour.
