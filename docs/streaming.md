# Streaming availability ("where to watch")

Movies and series that have a TMDB id show a **Where to watch** block on their media page: the
services that stream the title, offer it free or with ads, or rent or sell it in your country.

## Using it

1. Open *Settings > Streaming* and pick your **Region** (a country), or pick it the first time you
   open the block on a media page. It is saved per user, so every household member can use their
   own country. You can change it from the block as well.
2. Open a movie or series. Provider logos are grouped as **Stream** (subscription), **Free**,
   **Ads**, **Rent** and **Buy**; hover a logo for the name. **More options** opens the full list
   for your country (a TMDB watch page powered by JustWatch).
3. Works without a TMDB id (anime, manga) do not show the block.

The block says so when the title is not available in your region, when the source is turned off
(*Settings > Sources*, or in the server configuration), or when TMDB has no API key; the rest of
the page is never affected. A TMDB outage shows an error in the block only.

**Streaming data provided by JustWatch.** TMDB's terms require this credit, so it is always shown
with the data.

## API

| Request | Result |
|---|---|
| `GET /api/me/preferences` | includes `watch_region` (`null` until chosen) |
| `PATCH /api/me/preferences` `{"watch_region": "DE"}` | ISO 3166-1 alpha-2, any case, stored uppercase; unknown codes are rejected with 422; `null` clears it |
| `GET /api/watch/regions` | `[{code, name}]`, the bundled list of supported countries |
| `GET /api/media/{id}/watch?region=XX` | availability; `region` defaults to the saved one |

The watch response is `{region, link, flatrate[], rent[], buy[], free[], ads[], attribution,
reason}` where each provider is `{id, name, logo_url}`. When nothing could be looked up the lists
are empty and `reason` says why (still HTTP 200): `region not set`, `no TMDB id`,
`source disabled` (the user turned TMDB off), the configuration problem (missing `api_key`, or
turned off), or `not found at TMDB`. A TMDB outage is a 502 and a timeout a 504, like the other
provider calls. An unknown `region` is a 422.

## How it works

`watch_region` is a row in `user_preference` (no migration). The lookup is an optional provider
capability (`has_watch_providers`, see [providers.md](providers.md)); only TMDB implements it
([providers/tmdb.md](providers/tmdb.md)), cached for 12 hours. The region list is bundled in
`watch/regions.py`, a snapshot of the countries TMDB covers.

The development sandbox cannot reach TMDB: tests use hand-written fixtures shaped like the
documented response, and the real endpoint has not been exercised against live data.
