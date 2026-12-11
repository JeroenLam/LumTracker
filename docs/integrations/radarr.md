# Radarr

Connector `radarr` links LumTracker to a [Radarr](https://radarr.video) instance through the
Servarr API v3. Shared behaviour (instances, conflict policies, credentials, scheduling) is in
[../integrations.md](../integrations.md); the series counterpart is [sonarr.md](sonarr.md).
Both use one code base (`connectors/_arr.py`).

## Setup

1. In Radarr: *Settings > General > Security* and copy the **API key**.
2. In LumTracker (administrator): *Settings > Integrations > Add integration > Radarr*, enter
   the server URL and API key, save and press **Test connection**.
3. The test shows the **root folders**, **quality profiles** (with numeric ids) and **tags**.
   Put the ones you want into the settings. It also warns about values that do not exist.

| Setting | Meaning |
| --- | --- |
| Server URL | `http://nas:7878`, or `https://host/radarr` with a URL base. `http`/`https` only, no user name/password, no query string; trailing `/` removed. |
| API key | Stored encrypted, sent only in the `X-Api-Key` header. |
| Timeout | Per request, 1-120 s (default 20). |
| Root folder | Path new movies are added to (e.g. `/movies`). Needed to add movies. |
| Quality profile ID | Needed to add movies. |
| Tag IDs | Comma-separated tag ids for added movies (optional). |
| Minimum availability | `announced`, `inCinemas` or `released` (default). |
| Search on add | Search for a download as soon as a movie is added. |

The settings form is generated from the connector's schema, so root folder / profile / tag
choices are typed values taken from the connection test (the form has no dynamic selects).
Importing works without them; adding movies needs the root folder and quality profile.

## What syncs

| Direction | What happens |
| --- | --- |
| **in** (Radarr -> LumTracker) | Every movie in Radarr is matched to a LumTracker movie (by TMDB or IMDb id) or created through the TMDB provider, and added to your library as `planning` (`paused` when not monitored in Radarr). Existing entries are left alone, except for the conflict case below. Nothing is deleted. |
| **out** (LumTracker -> Radarr) | Entries with status `planning`/`current` of type `movie` that have a **TMDB id** are looked up (`/api/v3/movie/lookup?term=tmdb:ID`) and added (root folder, quality profile, tags, minimum availability, monitor "movie only", search flag). Movies already in Radarr are skipped: repeating the sync adds nothing twice. |
| **media page** | Status `available` (a file exists, summary shows its quality), `downloading` (in the queue), `monitored` (waiting for release) or `missing`, an **Open in Radarr** link (`<URL>/movie/<tmdbId>`) and the movie's single unit state. |

Watching state and scores are not exchanged.

### Conflict policy

As for Sonarr, the only disagreement is monitoring: an entry that is `planning`/`current` in
LumTracker for a movie that is **not monitored** in Radarr. `lumtracker_wins` (and
`newest_wins`, since Radarr has no change time) monitors the movie on `out` and changes nothing
on `in`; `remote_wins` leaves Radarr unmonitored on `out` and pauses the entry on `in`. Entries
with another status are never acted on, and Radarr is never unmonitored or deleted from.
Conflicts are counted in the sync log.

## ID mapping and limits

| Radarr field | LumTracker | Used for |
| --- | --- | --- |
| `tmdbId` | external id `tmdb` | adding movies; creating items on import; the media page |
| `imdbId` | external id `imdb` | matching local items and the media page (when no TMDB id is known) |

* A Radarr movie that LumTracker does not know is created from TMDB (needs the TMDB API key,
  [providers/tmdb.md](../providers/tmdb.md)); a TMDB failure or a missing id is reported per
  movie in the sync log (`unmatched: ...`), the run continues.
* **Out** needs a TMDB id; movies without one are counted as skipped (titles in the instance
  state `skipped_without_id` and in the log).
* `/movie` is not paginated (the full library is read at once); the queue is read page by
  page. HTTP 429 is retried up to twice honouring `Retry-After` (capped at 30 s).

## Network, security

Identical to Sonarr: private addresses are allowed on purpose (no SSRF protection, unlike the
image cache), only administrators configure instances, redirects are not followed, and the API
key is encrypted, header-only and redacted from errors and logs. See
[sonarr.md](sonarr.md#network-security).

## Troubleshooting

| Message | Cause |
| --- | --- |
| `Radarr rejected the API key (HTTP 401)` | Wrong or regenerated key. |
| `cannot reach Radarr (...)` / `did not answer in time` | Wrong host/port, network, or slow server. |
| `Radarr redirected the request` | The URL needs `https://` or the URL base. |
| `This server is Sonarr, not Radarr` | The URL points at another application. |
| `Connected, but quality profile N does not exist` | Pick an id from the test details. |
| `set the root folder and quality profile ...` | Adding movies needs both. |
| `unmatched: ...` | No TMDB id and no local match. |

## Tests

The sandbox cannot reach a real Radarr, so `backend/tests/fixtures/radarr/*` are hand-written to
match the documented Servarr v3 / Radarr v5 response shapes and served through
`httpx.MockTransport`; they are not recordings. The shared connector contract runs against it.
