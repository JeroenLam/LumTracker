# Sonarr

Connector `sonarr` links LumTracker to a [Sonarr](https://sonarr.tv) instance through the
Servarr API v3 (Sonarr v3 and v4). Shared behaviour (instances, conflict policies, credentials,
scheduling) is described in [../integrations.md](../integrations.md). The Radarr connector for
movies is [radarr.md](radarr.md); both share one code base (`connectors/_arr.py`).

## Setup

1. In Sonarr: *Settings > General > Security* and copy the **API key**.
2. In LumTracker (administrator): *Settings > Integrations > Add integration > Sonarr*, enter
   the server URL and API key, save, then press **Test connection**.
3. The test lists what the form needs, in its details: **root folders** (paths), **quality
   profiles**, **language profiles** (Sonarr v3 only) and **tags**, each with the numeric id.
   Copy the values you want into the settings and save. The test also tells you when a
   configured value does not exist on the server.

| Setting | Meaning |
| --- | --- |
| Server URL | `http://nas:8989`, or `https://host/sonarr` when behind a reverse proxy / URL base. Only `http`/`https`, no user name or password in the URL, no query string. A trailing `/` is removed. |
| API key | Stored encrypted, sent only in the `X-Api-Key` header. |
| Timeout | Per request, 1-120 s (default 20). |
| Root folder | The path new series are added to (e.g. `/tv`). Needed to add series. |
| Quality profile ID | Needed to add series. |
| Language profile ID | Sonarr v3 only; ignored by v4. |
| Tag IDs | Comma-separated ids put on added series (optional). |
| Series type | `standard` / `daily` for series added from LumTracker. Anime entries are always added as `anime`. |
| Monitor | Which episodes to monitor on an added series (`all`, `future`, `missing`, `existing`, `firstSeason`, `lastSeason`, `pilot`, `none`). |
| Search on add | Start searching for downloads immediately. |

`root_folder_path` and the profile/tag settings are plain fields: the settings form is
generated from the connector's schema, which has no dynamic selects, so you type the values the
connection test shows. Importing works without them; only *adding* series needs the root
folder and quality profile (otherwise the run fails with a message saying so).

## What syncs

| Direction | What happens |
| --- | --- |
| **in** (Sonarr -> LumTracker) | Every series in Sonarr is matched (see ID mapping) or created through the TMDB provider and added to your library as `planning` (as `paused` when it is not monitored in Sonarr). Existing entries are left alone, except for the conflict case below. Nothing is ever deleted. |
| **out** (LumTracker -> Sonarr) | Library entries with status `planning` or `current` of type `series` / `anime` that have a **TVDB id** are looked up (`/api/v3/series/lookup?term=tvdb:ID`) and added with the configured root folder, quality profile, tags, series type, monitor mode and search flag. Series that are already in Sonarr are skipped, so repeating the sync adds nothing twice. |
| **media page** | A "Connected services" entry per Sonarr instance: status (`available`, `partial`, `downloading`, `monitored`, `missing`), a summary such as "6 of 9 episodes downloaded, 1 downloading", an **Open in Sonarr** link (`<URL>/series/<titleSlug>`) and a state for each episode (`available`, `downloading`, `missing`, `unmonitored`). Specials (season 0) are not shown. |

Watch progress and scores are not exchanged: Sonarr does not track them.

### Conflict policy

The only thing both sides can disagree about is *monitoring*: LumTracker says "I want this"
(entry `planning`/`current`) while the series is **not monitored** in Sonarr. Entries with any
other status (completed, paused, dropped, repeating) express no wish, so nothing is decided and
Sonarr is never unmonitored or deleted from.

| Policy | `out` | `in` |
| --- | --- | --- |
| `lumtracker_wins` | Sonarr's series is set to monitored | nothing changes in LumTracker |
| `remote_wins` | Sonarr is left unmonitored | the entry becomes `paused` |
| `newest_wins` | Sonarr cannot say when it changed, so it behaves like `lumtracker_wins` | same |

Each such disagreement is counted in the sync log's `conflicts`.

## ID mapping and limits

| Sonarr field | LumTracker | Used for |
| --- | --- | --- |
| `tvdbId` | external id `tvdb` | adding series to Sonarr; matching entries and the media page |
| `tmdbId` (Sonarr v4) | external id `tmdb` | creating the item through the TMDB provider on import; matching |
| `imdbId` | external id `imdb` | matching only |

* **Series** (`seriesType` standard/daily) are matched to an item that already has one of the
  ids; otherwise, if Sonarr gave a TMDB id, the item is fetched from TMDB and added. A series
  with neither a known local match nor a TMDB id (for example any series on Sonarr v3, which
  has no `tmdbId`) is reported as **unmatched** in the sync log and skipped; add it in
  LumTracker once and the next sync links it. TMDB must be configured
  ([providers/tmdb.md](../providers/tmdb.md)).
* **Anime** (`seriesType` anime) become LumTracker type `anime`, whose metadata comes from
  AniList/MAL. Sonarr does not know **AniList or MAL ids**, and LumTracker's anime do not
  carry TVDB ids, so there is no id to match on. The connector therefore (1) tries the shared
  ids (the anime may be tracked as a TMDB series), then (2) an **exact, unique title match**
  (title or alternative title, case/punctuation-insensitive) against anime already in
  LumTracker. Anything else is reported as `unmatched anime` and never guessed. Matches by
  title are logged. The same title rule is used for the media page link of an anime.
* **Out** needs a TVDB id: anime from AniList/MAL (no TVDB id) are counted as skipped, the
  titles are kept in the instance state (`skipped_without_id`) and logged, not sent.
* The media page finds a series by TVDB id, then TMDB id (not by IMDb id).
* Sonarr's `/series` endpoint is not paginated (the whole library is read at once); the
  download queue is read page by page. Requests answered with HTTP 429 are retried up to twice,
  honouring `Retry-After` (capped at 30 s).

## Network, security

* Sonarr normally lives on a private network (LAN address, docker hostname), so unlike the
  image cache **no SSRF protection is applied** to this URL, and private/loopback addresses are
  allowed on purpose. Only administrators can create or edit instances, and the media page only
  shows links and counts, never raw responses. Do not point an instance at a service you would
  not trust with your API key.
* Redirects are **not followed** (the key would otherwise travel to another host); a redirecting
  server gives an error pointing at the URL (http vs https, URL base).
* The API key is a secret field: encrypted at rest, write-only in the API, sent only as the
  `X-Api-Key` header (never in a URL), and removed from errors and logs.

## Search for new episodes

Sonarr (and Radarr) can be asked to search for a new episode the moment LumTracker detects it,
through an [automation](../automation.md) rule with the `search` action.

## Troubleshooting

| Message | Cause |
| --- | --- |
| `Sonarr rejected the API key (HTTP 401)` | Wrong or regenerated key. |
| `cannot reach Sonarr (ConnectError)` / `did not answer in time` | Wrong host/port, container network, firewall, or a slow server (raise the timeout). |
| `Sonarr redirected the request` | The URL needs `https://` or the URL base (`/sonarr`). |
| `Sonarr has no /api/v3/... (HTTP 404)` | Wrong URL base, or an old Sonarr (v2). |
| `This server is Radarr, not Sonarr` | The URL points at another Servarr application. |
| `Connected, but quality profile 9 does not exist` | A configured id is not on the server; pick one from the details. |
| `set the root folder and quality profile ...` | Adding series needs both settings. |
| `unmatched: ...` / `unmatched anime: ...` | See ID mapping above. |
| `... provider 'tmdb' is not enabled` | Import needs the TMDB API key. |

## Tests

The sandbox cannot reach a real Sonarr, so `backend/tests/fixtures/sonarr/*` are hand-written
to match the documented Servarr v3 / Sonarr v4 response shapes (and are served through
`httpx.MockTransport`), not recordings. Re-record them against a real instance when you have
network access. The shared connector contract runs against the connector.
