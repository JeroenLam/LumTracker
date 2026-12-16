# Steam

`lumtracker.providers.sources.steam` is the source for **adding computer games** from the Steam
store to the Games module ([../games.md](../games.md)). Steam serves **no media type**: its
`media_types` is empty, so aggregation, search and discovery never ask it. It is registered like the
other sources so that *Settings > Sources* (per-user on/off, *Test*) and `[providers.steam]` work the
same way. Its calls are made by the Games endpoints `search-steam`, `from-steam` and
`refresh-steam` ([../games.md](../games.md#api)).

> **Unverified against the live store.** The development sandbox cannot reach
> `store.steampowered.com` (the agent proxy refuses the host), so no response was recorded. The JSON
> the parser reads is **hand-written** from what the public store endpoints are known to return,
> and every test replays it through an `httpx.MockTransport`. Before relying on the feature, check
> a real search and a real app (a game, a free game, a DLC, an unknown id) against the live store
> and re-record the shapes below. The terms wording and the rate limit are also unverified (see
> [Terms and attribution](#terms-and-attribution)).

## No key needed

Steam's store endpoints need no key or login, so the source is **enabled by default** and shows under
*Settings > Sources* in a *Games* group, where each user can switch it off
([../sources.md](../sources.md)). Switching it off makes the Games search and add answer **503** with
the reason (*Steam is turned off for you under Settings > Sources*). The server can switch it off
with `[providers.steam] enabled = false` or `LUMTRACKER_PROVIDERS__STEAM__ENABLED=false`; then the
Games endpoints answer 503 and manual games keep working.

Options (`[providers.steam]`): `timeout_seconds` (15), `retries` (2) and `deadline_seconds` (25), the
same as the other sources. Requests send the User-Agent `LumTracker (self-hosted media and game
tracker)` and go through the shared HTTP client (retry with backoff, deadline, `Retry-After`, caching,
`bypass_caches`).

## What it uses

Both are public, undocumented endpoints of the Steam store (`https://store.steampowered.com`):

| Endpoint | Used for | Parsed fields |
|---|---|---|
| `GET /api/storesearch/?term=...&l=english&cc=us` | Search by name (`search-steam`) | `items[]`: `type` (only `app`; packages and bundles carry package ids and are skipped), `id`, `name`. Duplicates are dropped |
| `GET /api/appdetails?appids=<id>&l=english` | Details when adding and refreshing (`from-steam`, `refresh-steam`) | `success` (false is *not found*), `data.type`, `data.name`, `data.release_date.date`, `data.header_image`, `data.developers`, `data.categories[].description`, `data.is_free` |

A search hit has no year or type, so the add step reads the details first. The store's answer for an
unknown id is `success: false` (404 in the API). A `null` entry, which the store sends while it
throttles, is treated as *unavailable* (502), not as not found.

Caching: search answers for **1 hour**, details for **6 hours**. A *Refresh from Steam* asks the
store again (it bypasses the cache) but still goes through the rate limiter.

## Rate limit

The store is undocumented and throttled per IP. Community reports put it at roughly **200
`appdetails` calls per 5 minutes** per IP; that is a community estimate, not a Valve guarantee. The
client sends at most **30 requests per minute**, well below it, and caches as above. A 429 is retried
with the server's `Retry-After` and then answers **429** in the Games API (*Steam is rate limiting
requests; try again shortly*).

## Terms and attribution

Valve's terms for the Steam Web API and the store are not checked here: the Steam terms page could not
be reached from the sandbox. Until they are checked, the UI follows this practice:

* Wherever Steam data is searched or shown (the *Search Steam* tab, a Steam game's page, and the
  games list when it shows one) the UI shows *Data from the **Steam store*** with a link to
  `https://store.steampowered.com`, and the line *Steam and the Steam logo are trademarks of Valve
  Corporation.* (`SteamAttribution` in `frontend/src/features/games/Attribution.tsx`).
* The store's own pages are linked from each game (*View on Steam*,
  `https://store.steampowered.com/app/<id>/`).
* Confirm this wording and whether a commercial use or a rate-limit agreement applies before any
  release that is used by more than one person.

## What is stored

A game added from Steam has `source = steam`, `kind = video` (the user can change the kind), its
`steam_app_id`, `name`, `year` (the year of the release date; none for *Coming soon* or no date),
`image_url` (the header image, https only), `designers` (the store's developers) and `categories`
(the store's category names, such as *Single-player* or *Multi-player*). `notes` stay empty.

The store gives **no player counts**, so `min_players` and `max_players` are not set from Steam; the
categories are kept so the library can show them. The price and the description are not stored.
Free games are added like any other game (no price is stored).

`steam_app_id` is unique per user (NULL, every other game, never collides), so adding an app twice is a **409** with `details.game_id`, and the search flags an app
the user already has. See [../games.md](../games.md#data-model) and migration `0022`.

A non-game app (DLC, demo, soundtrack, ...) is refused with **422** when adding. The store's
`type` is `game` for games; an app with no type is accepted.

## Errors

| Situation | Games API |
|---|---|
| Unknown app id | 404 |
| Not a game (DLC, demo, ...) | 422 on add |
| Already one of the user's games | 409 with `details.game_id` (no store call) |
| Source off for the user, or off in the server configuration | 503 with the reason |
| Store rate limit | 429 |
| Store unreachable, 5xx, throttled `null`, malformed answer | 502 |

## Limits

* No discovery, recommendations, units or schedule; Steam is only a source for adding games.
* The search is the store's search: it can return DLC and other apps; those are refused on add.
* Store data is undocumented and can change without notice; a change shows up as a 502 or as
  missing fields, never as a crash.
