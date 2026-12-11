# Jellyfin

Connector id `jellyfin`. Synchronises the **watch state** of one Jellyfin user for the movies and
series in your LumTracker library, in both directions, and adds a "Play in Jellyfin" link and
episode availability to the media page. Module: `lumtracker.integrations.connectors.jellyfin`
(shared logic in `lumtracker.integrations.mediaserver`). General concepts, conflict policies and
the webhook endpoint: [../integrations.md](../integrations.md).

## Setup

1. In Jellyfin: *Dashboard > API Keys > +* creates a key for "LumTracker". Find the **user id**
   of the account whose watch state you want (*Dashboard > Users > the user*, the address
   contains `userId=...`; a 32-character hex GUID).
2. In LumTracker (administrator): *Settings > Integrations > Add integration > Jellyfin*.

| Setting | Meaning |
| --- | --- |
| Server URL | `http://host:8096` (http/https only, no user name/password in the URL, no query string). Redirects are **not** followed: use the final address. |
| API key | Sent as `Authorization: MediaBrowser ..., Token="<key>"`, never in a URL. Stored encrypted, write-only. |
| Jellyfin user ID | Whose played/unplayed state is read and written. |
| Libraries | Optional comma-separated library/collection ids (`ParentId`); empty means everything. |
| Public URL | Optional. Used for the "Play in Jellyfin" link when the server URL is an internal address. |
| Page size / Timeout | 50-500 items per request (default 200); request timeout 1-120 s (default 20). |

*Test connection* calls `GET /System/Info/Public` (version, server name) and then
`GET /Users/{id}` with the key, so a wrong key or user is caught. Choose a **direction**
(`in`, `out` or `both`), a [conflict policy](../integrations.md#conflict-policies) and an
interval; the interval poll is also the fallback when webhooks are missed.

Jellyfin lives on your own network, so, unlike the image cache, **no private-address (SSRF)
protection is applied** to this URL. Only administrators can create or edit instances; the
instance acts on its owner's library.

## What syncs

Only works that are **already in your LumTracker library** are touched. Nothing is imported from
the server and no media is ever created, so matching can never produce duplicates. Per unit:

* **In**: an episode/movie played in Jellyfin becomes a per-unit progress record in LumTracker
  with source `jellyfin` (`completed_at` = Jellyfin's `LastPlayedDate`). The entry's progress and
  status then follow the normal library rules (first progress moves *planning* to *current*,
  finishing a known-length show completes it).
* **Out**: a unit watched in LumTracker is marked played (`POST /Users/{id}/PlayedItems/{item}`);
  one you un-watched in LumTracker is marked unplayed (`DELETE ...`).
* **Remote unplays**: when Jellyfin marks something unplayed that was in sync before, the
  conflict policy decides (see below).

Multi-episode files (`IndexNumberEnd`) cover every episode in their range. Specials (season 0)
and episodes LumTracker has no unit for are counted as "unmapped" and left alone.

### Conflicts and the "in sync" memory

A unit is only in conflict when the two sides disagree **and both are known to have been in
sync before**. LumTracker remembers, per library entry, the units that were watched on both sides
after the last run (`state.snapshot`, ids only, no secrets, about one number per watched unit).

| Situation | Result |
| --- | --- |
| Played remotely, never seen locally | Imported (no conflict) |
| Watched locally, unplayed remotely, never synced | Pushed on `out` (no conflict) |
| Un-watched in LumTracker, still played in Jellyfin (was in sync) | policy |
| Unplayed in Jellyfin, still watched in LumTracker (was in sync) | policy |

`lumtracker_wins`: LumTracker's state is kept and pushed on `out`. `remote_wins`: Jellyfin's
state is applied locally on `in`. `newest_wins`: compares LumTracker's change time with
Jellyfin's `LastPlayedDate`; "unplayed" has no timestamp, so it loses to a watched unit.
Conflicts are counted in the sync log when they are acted on.

## Matching rules and limits

1. **Provider ids**: the item's `ProviderIds` (`Tvdb`, `Tmdb`, `Imdb`) against LumTracker's
   `tvdb`/`tmdb`/`imdb` external ids of the same kind (movie/series). TMDB ids of movies and
   series are separate namespaces. Series added from TMDB carry `tvdb`/`imdb` cross-references.
2. **Title fallback** (only if no id matched): normalised title (case, accents, punctuation) plus
   production year against the entry's title and alternative titles. A candidate with a
   *different* id for a provider Jellyfin also reports is rejected (a remake is not a match).
3. **Ambiguity is never guessed.** If ids point at several entries, or several entries fit the
   title, the item is reported as an error ("ambiguous, not synced") and left alone.

The run report (`unmatched`, `ambiguous`, `matched_by_id`, `matched_by_title`, `duplicates`,
`unmapped_units`, and up to 20 titles of each kind) is stored with the instance state and logged.
Server items LumTracker does not track are counted as skipped.

Known limits: episodes are matched on **(season, episode number)** as numbered by TMDB; a server
using another episode order (TVDB "absolute"/DVD order, merged seasons) will leave those units
unmapped. A listing is bounded to 50,000 items per library scope; beyond that the run reports a
warning and stops. A run walks the whole server every time (needed to notice unplays); on very
large libraries prefer webhooks plus a longer interval.

## Webhook (near-instant updates)

Install the **Webhook** plugin (*Dashboard > Plugins > Catalog*), then add a **Generic
Destination**:

* Webhook URL: `https://<lumtracker>/api/integrations/webhook/<instance id>`
* Notification types: *Playback Stop*, *User Data Saved* (and *Item Added* is not needed)
* Users: your user only. Item types: Movies, Episodes.
* Header: `X-Webhook-Secret` = the secret shown once when you created/rotated the webhook
  secret of the instance (*New webhook secret*). Also add `Content-Type: application/json`.
* Template (Handlebars):

```
{
  "NotificationType": "{{NotificationType}}",
  "ItemId": "{{ItemId}}",
  "ItemType": "{{ItemType}}",
  "UserId": "{{UserId}}"
}
```

Only `ItemId` is required. LumTracker does not trust the event's contents: it re-reads that one
item (and its series) for the configured user from Jellyfin and applies just that unit, so a
forged or stale event cannot set state. Events for other Jellyfin users (when `UserId` is given),
item types other than movies/episodes, deleted items and items LumTracker does not track are
skipped. Webhooks are ignored on `out`-only instances. Prefer the header; the `?token=` query
form also works but ends up in access logs.

## Media page

"Play in Jellyfin" links to `<public url or server URL>/web/index.html#!/details?id=<item id>`.
Status is `available`, or `partial` when the server lists episodes it does not have (Jellyfin's
"display missing episodes" setting), e.g. "9 of 12 episodes available"; each episode is reported
individually. Series are found by provider id (`AnyProviderIdEquals`), then by unique title.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| "rejected the credentials (HTTP 401)" | API key revoked or mistyped; re-enter it. |
| "does not know that item (HTTP 404)" on test | Wrong user id. |
| "redirect" error | The URL redirects (http to https, or a path); enter the final address. |
| Nothing syncs, many "unmatched" | The works are not in your library, or lack tvdb/tmdb/imdb ids; add them via search, check the report in the sync log state. |
| "ambiguous, not synced" | Two library entries share the title; make sure each has external ids. |
| Webhook returns 401 | Wrong/rotated secret, instance disabled, or webhook switched off. |
| Episodes stay unmapped | The server's numbering differs from TMDB's. |

## Tests

The sandbox has no real Jellyfin: the tests use `httpx.MockTransport` with hand-written
fixtures that follow the documented API shapes (not recordings). Endpoints such as
`AnyProviderIdEquals` and the webhook plugin's template variables should be re-checked against a
real server.
