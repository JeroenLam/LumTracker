# Sources: turning metadata providers off per user

A source (provider) that is slow or down, such as Jikan when MyAnimeList does not answer, should
not hold up every search. Each signed-in user can switch sources on or off for themselves and
test whether a source answers. Code: `backend/src/lumtracker/sources/`, UI: *Settings*
(`/settings`), see [ui-settings.md](ui-settings.md).

## Rules

* **Global configuration wins.** A provider with `enabled = false` in `config.toml`, or one that
  needs an API key it does not have, is *globally disabled*: it is listed (with the reason) but
  cannot be switched on by a user.
* **Default is on.** Only explicit choices are stored (table `user_provider_preference`,
  migration `0012`, primary key `(user_id, provider)`); no row means enabled. Switching a source
  back on deletes the row. Rows are removed with the user.
* **Only per-user, interactive features honour the choice:** search and discovery. Server-side
  work does not: adding to the library (`POST /api/library` with an explicit `provider`),
  scheduled refresh and integrations keep using the provider named or configured by the server.

## API

All endpoints need a signed-in user (any role).

| Endpoint | Meaning |
|---|---|
| `GET /api/sources` | Every registered provider: `name`, `display_name`, `media_types`, `has_units`, `has_schedule`, `has_recommendations`, `discovery`, `globally_enabled`, `disabled_reason`, `user_enabled`, `effective_enabled` (global and user choice). Priority order. |
| `PUT /api/sources/{provider}` `{"enabled": false}` | Store the caller's choice and return the updated entry. `404` unknown provider; `409` for a globally disabled provider (the global setting wins, nothing to toggle). Idempotent. |
| `POST /api/sources/{provider}/test[?media_type=]` | One tiny live request: a search for a fixed short query (`one piece` for anime and manga, `dune` for movies, series and books), `limit` 1, bounded by `aggregation.provider_timeout`. Returns `{ok, latency_ms, error, media_type}`; the media type defaults to the first one the provider serves. |

The test works even when the caller has the source switched off (so it can be checked before
being switched back on). It answers `409` for a globally disabled provider, `404` for an unknown
one and `422` for a media type the provider does not serve. It is **rate limited** to one test
per provider every 5 seconds per user (`429` with `Retry-After`), in memory per process, to
avoid hammering free APIs. `error` is the provider's own message (`timed out after 30s`,
`gave up after 28s`, ...) with credentials removed (configured option values and `key=`/`token=`
URL parameters are replaced by `***`); unexpected bugs are reported as
`unexpected error: <ExceptionName>` only.

## Effect on search and discovery

* Disabled sources are **not asked** (no timeout) and are reported in `providers[]` with
  `status: "disabled"` (no error, count 0) so clients can say "N sources turned off" instead of
  showing a failure. Only sources that would have been asked appear: a provider that cannot
  serve the request anyway (wrong media type, no discovery list) is not listed.
* If every source that could serve the request is turned off, the response is still `200` with
  empty `results` and a `message` ("All sources for anime are turned off. Turn one on in
  Settings to search."). `message` is `null` otherwise.
* `GET /api/search` also takes `providers=anilist,jikan`: restrict one request to those
  providers. It is intersected with the user's choice (it can never re-enable a source) and
  unknown names give `422`. Sources the request leaves out are not reported at all.
* Other users are unaffected; the discovery cache is per provider, so it is shared safely.

See [search.md](search.md) and [discovery.md](discovery.md).
