# Plex

Connector id `plex`. Synchronises the **watch state** of the Plex account that owns the token
for the movies and series in your LumTracker library, in both directions, with optional webhooks
(Plex Pass), a "Play in Plex" link and availability on the media page. Module:
`lumtracker.integrations.connectors.plex` (shared logic in `lumtracker.integrations.mediaserver`;
PIN login helpers in `lumtracker.integrations.plexauth`). General concepts, conflict policies and
the webhook endpoint: [../integrations.md](../integrations.md). Matching rules, the in-sync memory
and the conflict table are the same as for [Jellyfin](jellyfin.md#what-syncs).

## Setup

| Setting | Meaning |
| --- | --- |
| Server URL | `http://host:32400` (http/https only, no credentials in the URL, redirects are not followed). |
| Plex token | `X-Plex-Token`, sent as a **header** only (never in a URL or a log). Stored encrypted, write-only. |
| Machine identifier | Optional; detected from `/identity` when empty. If set, the connection test checks it. |
| Library sections | Optional comma-separated section numbers (`key` in `/library/sections`); empty means all movie and TV libraries. Music and photo sections are ignored. |
| Public URL | Optional. If set, "Play in Plex" opens `<url>/web/index.html#!/server/<machine>/details?...` instead of app.plex.tv. |
| Page size / Timeout | 50-500 items per request (default 200); timeout 1-120 s (default 20). |
| Scrobble playback | On by default; see [Scrobbling](#scrobbling-live-watch-tracking). |
| Watched threshold | 1-100 percent (default 90) at which a stopped play counts as watched. |
| Plex account | Optional Plex user name; only its playback events are scrobbled. |

*Test connection* calls `GET /identity` (version, machine id) and `GET /library/sections` with
the token, and checks that the selected sections exist.

Plex runs on your own network, so **no private-address (SSRF) protection is applied** to the URL,
unlike the image cache. Only administrators can create or edit instances.

### Getting a token

* **Easiest**: in Plex Web open any item, *Get Info > View XML*; the address contains
  `X-Plex-Token=...`. Copy only the value into the token field.
* **PIN login (library)**: `lumtracker.integrations.plexauth` implements Plex's PIN flow, for a
  future "Sign in with Plex" button (there is no UI for it yet):

  ```python
  pin = await create_pin(client_identifier)   # POST https://plex.tv/api/v2/pins?strong=true
  print(pin.auth_url)                         # the user opens it and approves "LumTracker"
  token = await wait_for_token(pin, client_identifier)   # polls GET /api/v2/pins/{id}
  ```

  `client_identifier` is any stable random string for this installation. Treat the token like a
  password.

## What syncs

Per-unit watch state (`viewCount > 0` is watched, `lastViewedAt` its time), for works already in
your library: Plex plays become progress records with source `plex`; units watched in
LumTracker are scrobbled (`GET /:/scrobble?key=<ratingKey>&identifier=com.plexapp.plugins.library`)
and units you un-watched in LumTracker are unscrobbled (`/:/unscrobble`). Sections are read with
`includeGuids=1` in pages of the configured size, with a hard limit of 50,000 items per section
(a warning is reported when reached). Nothing is created in LumTracker or in Plex.

## Matching

Plex items expose a `Guid` array (`tvdb://`, `tmdb://`, `imdb://`, `plex://`); the legacy
`com.plexapp.agents.thetvdb://` / `themoviedb://` / `imdb://` agent guids are understood as well.
Matching order, ambiguity handling and the report are identical to
[Jellyfin](jellyfin.md#matching-rules-and-limits): ids first, then title + year, never a guess.
`plex://` guids have no LumTracker equivalent and are ignored. Episodes are matched on
(season, episode) as Plex numbers them, so a library using a different episode order than TMDB
leaves those units unmapped.

## Webhooks (Plex Pass)

Plex posts events from the server to a URL you configure in *Settings > Webhooks*. Plex cannot
send custom headers, so use the query-token form of the LumTracker webhook URL:

```
https://<lumtracker>/api/integrations/webhook/<instance id>?token=<webhook secret>
```

The secret is shown once when you create or rotate it (*New webhook secret*). The URL contains a
credential: use https and keep it out of shared logs. Plex sends `multipart/form-data` with a JSON
`payload` field (and sometimes a poster image); LumTracker decodes the `payload` field and
ignores other parts. The secret is checked before the body is read and the 256 KiB body limit
applies, as for every webhook.

Events that can change watch state (`media.scrobble`, `media.stop`, `media.markplayed`,
`media.markunplayed`) cause LumTracker to re-read that item (and its show) from the server and
apply only that unit; other events (`media.play`, `media.rate`, `library.new`, ...) are skipped.
The state is always read back from the server for the token's account, so events about other
users cannot change anything. Webhooks are ignored on `out`-only instances. If a webhook is not
delivered, the next scheduled poll catches up.

### Scrobbling (live watch tracking)

`media.scrobble` (Plex's own "watched" flag, sent at about 90 %) and `media.stop` mark that
episode/movie watched **while it is played**, without waiting for the next poll:

* `media.scrobble`: the unit is marked complete now.
* `media.stop`: complete when `Metadata.viewOffset / Metadata.duration` (milliseconds) reaches the
  **watched threshold** (default 90 %, set per instance, so e.g. 80 % works even though Plex
  itself would not have flagged it). Below the threshold nothing is written; a `media.stop`
  without both numbers falls back to the server's state for the item.
* **Scrobble playback** off: both events are ignored (`media.markplayed`/`markunplayed` still
  reconcile the item).
* **Plex account**: events carry the account that played (`Account.title`). Plex events cannot be
  tied to the token's account otherwise, so set this when other people use the server;
  with it empty a play by any account counts.

The item is identified by re-reading its `ratingKey` from Plex; the unit is marked with source
`plex` and `completed_at` = now through the normal library rules. It follows the instance's
**direction** (ignored on `out`) and **conflict policy** exactly like a poll would (a unit already
watched locally is untouched; a unit you un-watched after it was in sync is decided by the
policy). It is **idempotent**: a second event for the same item within 10 minutes is skipped
without touching the database (`state.scrobbled`, rating key and time only), and a unit that
already has progress is never written twice.

## Media page

"Play in Plex" links to
`https://app.plex.tv/desktop/#!/server/<machineId>/details?key=%2Flibrary%2Fmetadata%2F<ratingKey>`
(or your public URL). Status is `available` with the number of episodes on the server and each
episode listed as available (Plex does not know which episodes are missing). Works are found by
guid, then by unique title in the selected sections.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| "rejected the credentials (HTTP 401)" | Token invalid or revoked; get a new one. |
| "machine identifier does not match" | The URL points at another server. |
| "Library section(s) not found" | Section numbers come from `/library/sections` (`key`). |
| No webhook arrives | Needs Plex Pass and a URL reachable from the Plex server; check the 401/413/429 responses in Plex's logs. |
| Many "unmatched" | The works are not in your LumTracker library or have no tvdb/tmdb/imdb id; the Plex library may use the legacy agent without guids. |

## Tests

The sandbox has no real Plex Media Server or plex.tv access. Tests use `httpx.MockTransport` with
hand-written fixtures that follow the documented `MediaContainer` shapes (not recordings); the
PIN helpers are tested against a fake plex.tv. The exact set of Plex webhook event names and the
scrobble endpoints should be re-checked against a real server.

The scrobbling payloads (`media.scrobble`, `media.stop` with `Metadata.viewOffset`/`duration` and
`Account.title`) are **hand-written** from Plex's documented webhook format, not recordings;
verify them against a real server.
