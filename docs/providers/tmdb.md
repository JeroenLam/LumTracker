# TMDB (The Movie Database)

Provider `tmdb` serves `movie` and `series` through the [TMDB v3 API](https://developer.themoviedb.org/reference).
Module: `lumtracker.providers.sources.tmdb`. It needs an API key and is reported as disabled,
with the reason, until one is configured (`GET /api/providers`).

## Configuration

```toml
[providers.tmdb]
api_key = "..."          # v3 API key (32 hex chars) or v4 read access token (JWT)
language = "en-US"       # optional, metadata language
include_adult = false    # optional, adult titles in search results
```

```sh
LUMTRACKER_PROVIDERS__TMDB__API_KEY=...
```

* A v3 key is sent as the `api_key` query parameter, a v4 token as `Authorization: Bearer`.
  The style is detected from the shape (a JWT has two dots).
* The key is held as a `SecretStr`, kept out of cache keys, and scrubbed from every log line and
  error message by the shared HTTP client (the `httpx` logger is silenced as well). It is never
  returned by the API.
* HTTP 401 becomes a `ProviderConfigError` ("TMDB rejected the API key"), 404 `NotFound`, 429
  `RateLimited` after retries (with `Retry-After`), 5xx/network `ProviderUnavailable`.

## Mapping

| TMDB | LumTracker |
|---|---|
| movie | `media_type=movie`, `format=movie`, `unit_count=1`, one unit of kind `movie` (number 1) with release date and runtime |
| tv | `media_type=series`, `format=tv`, one `episode` unit per regular episode, `season_number` = TMDB season, `number` = episode in season |
| `Released` / `Ended` | `finished` |
| `Returning Series` | `releasing` |
| `Canceled` | `cancelled` |
| `Planned`, `In Production`, `Post Production`, `Rumored`, `Pilot` | `not_yet_released` |
| `release_date` / `air_date` | `start_date` and `MediaUnit.released_at` (midnight UTC) |
| `vote_average` (0-10) | `average_score` (0-100); unrated works have none |
| poster / backdrop | `poster` / `backdrop` images, base URL and sizes from `/configuration` (cached 24 h, defaults if unavailable) |
| crew/cast/created_by/companies | credits: director, writer, creator, top 10 actors, up to 3 studios |
| `imdb_id`, `external_ids.tvdb_id` | `cross_references` `imdb` / `tvdb`, stored as `ExternalId` rows for Sonarr/Radarr/Jellyfin/Plex matching |

Notes:

* `unit_count` of a series is only set once it is `Ended` or `Canceled`; while it is running the total
  is unknown (as for airing anime with no announced count), so finishing the known episodes does not
  complete the entry.
* Specials (TMDB season 0) are not tracked; `season_number 0` keeps its meaning of "no seasons".
* TMDB movie and tv ids overlap; `ExternalId` is unique per media type, so both can coexist.
* Seasons are fetched with `append_to_response=season/N` in chunks of 20 per request; details and
  units share one cached details request. Rate limit 30 requests/second, cache 30 minutes.

## Collections and relations

A movie whose details carry `belongs_to_collection` gets `sequel`/`prequel` relations. The
provider fetches `GET /collection/{id}` (through the shared HTTP client, cached for 6 hours and
bypassed by a forced refresh), orders the `parts` by `release_date` (parts without a valid date
last, ties and undated parts by TMDB id) and relates each movie to the previous part
(`prequel`) and the next one (`sequel`). Relations name the TMDB movie id with
`media_type=movie`, so they resolve in the movie namespace (a tv show with the same number is
never matched). As for every provider, the aggregation stores a relation only when the related
movie already exists locally ([aggregation.md](../aggregation.md)), so a collection with a single
local part stores nothing.

A collection that cannot be fetched (404, 5xx, network) is logged and skipped: the movie still
refreshes, and relations already stored are never removed. A movie without a collection, and
every series (TMDB has no collection concept for tv), emits no relations. See
[franchise.md](../franchise.md) for how an existing library picks them up.

## Discovery

Capabilities: `trending` and `popular` lists plus recommendations; **no seasonal chart** (TMDB has
none, so the discovery service simply does not ask TMDB for it).

| Method | Endpoint |
|---|---|
| `discover(trending)` | `/trending/{movie,tv}/week` |
| `discover(popular)` | `/{movie,tv}/popular` |
| `recommendations` | `/{movie,tv}/{id}/recommendations` |

Only the first page (20 hits) is read. Hits are mapped like search results (poster from the
configuration endpoint, year from the release date); untitled and repeated ids are skipped.

## Watch providers ("where to watch")

Capability `has_watch_providers`: `watch_providers(external_id, media_type, region)` returns a
`WatchAvailability` (region, `link`, and the `flatrate` / `rent` / `buy` / `free` / `ads` lists)
from `GET /{movie,tv}/{id}/watch/providers`, which TMDB fills from JustWatch.

* One request returns **every** country, so the whole document is cached for **12 hours** (the
  region is not part of the cache key) and switching regions costs no request. It goes through
  the shared HTTP client: same API key handling (v3 key or v4 token, scrubbed from errors),
  timeouts, retries and error mapping.
* Each provider is `{id, name, logo_url}`; the logo is `https://image.tmdb.org/t/p/w92{logo_path}`
  (`null` without a logo). Entries without an id or name and repeated ids are skipped. A region
  TMDB has no data for yields an empty result, not an error. Only an `https://` link is kept.
* **Attribution is required.** TMDB's terms ask apps that show this data to credit JustWatch.
  The provider returns `attribution = "Streaming data provided by JustWatch"`, `GET
  /api/media/{id}/watch` forwards it and the UI shows it under the section and in Settings.
  Do not remove it.
* The endpoint, the `watch_region` preference and the UI are described in
  [streaming.md](../streaming.md).

## Tests

The sandbox cannot reach TMDB, so `tests/fixtures/tmdb/*` are hand-written to match the documented
response shapes, not recordings. Re-record them when you have network access. The shared provider
contract runs against them, plus pagination, missing fields, 401, 429 and secrecy tests. The
discovery fixtures (`trending_movie.json`, `popular_tv.json`, `recommendations_*.json`) are
hand-written from the documented shapes too. So are the watch provider fixtures
(`watch_movie_603.json`, `watch_tv_95396.json`, `watch_empty.json`, used by `tests/test_watch.py`);
they are shaped like the documented `/watch/providers` response, not recorded from TMDB.

## Alternate titles on search hits

Movies and series are returned in the configured `language`, so the translated `title` / `name` is
reported as the English title and a differing `original_title` / `original_name` as the native one
(the same rule the details mapping uses). A hit without a translated title only carries the
native one. See [titles.md](../titles.md).
