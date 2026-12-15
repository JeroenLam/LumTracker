# BoardGameGeek

`lumtracker.games.bgg` is the source for **adding games** to the Games module
([../games.md](../games.md)). Board games are not `Media`, so it is deliberately *not* a
metadata provider in the media registry (`providers/base.py`, aggregation, *Settings > Sources*):
it is a small interface of its own that reuses the shared HTTP client
(`lumtracker.providers.client`: retry, backoff, deadline, response cache, rate limit,
`bypass_caches`) and the provider error types.

> **Unverified against the live service.** The development sandbox could not reach
> `boardgamegeek.com`. The XML under `backend/tests/fixtures/bgg/` is **hand-written** from the
> documented XML API 2, not recorded. The authentication scheme and BGG's terms below are written
> from memory and **must be re-checked against BGG's current API terms** before relying on them.

## Authentication (token required)

BGG has moved to requiring a registered application and an access token for the XML API. The
token is sent as `Authorization: Bearer <token>` (verify this against BGG's current
documentation). Set it in `.env`:

```
LUMTRACKER_PROVIDERS__BGG__TOKEN=...
```

or `[providers.bgg] token = "..."` in `config.toml`. `[providers.bgg] enabled = false` switches the
source off.

Without a token, or when BGG answers **401 or 403**, `search` and `get` raise
`ProviderConfigError` ("BoardGameGeek requires an access token ... You can still add games
manually"). **Creating games by hand always keeps working**; only the BGG lookup is lost. The token
is scrubbed from log lines and error messages. A descriptive `User-Agent` is sent on every request.

## Terms and attribution

BGG's API terms restrict commercial use and require attribution. LumTracker is a self-hosted
personal tracker; if you run it commercially, check the terms and ask BGG. Whenever BGG data is
shown, the UI must display BGG's **"Powered by BoardGameGeek" logo/credit** with a link back. The Games
screens do this in the BGG search, on games with a BGG id and on the games list (see
[../games.md](../games.md#ui)). BGG also rate limits: the client sends at most
one request per second and caches responses (search 1 hour, details 6 hours).

## Client API

```python
from lumtracker.games.bgg import get_bgg_client, GameSearchResult, GameDetails

client = get_bgg_client(settings)          # one shared client per token; settings optional
results = await client.search("catan", include_expansions=False, limit=20)  # list[GameSearchResult]
game = await client.get(13)                # GameDetails
client.configured                          # False without a token (calls raise ProviderConfigError)
```

* `GameSearchResult` (frozen): `bgg_id`, `name` (primary name), `year`, `is_expansion`. BGG's search
  returns no images or details; call `get` for those.
* `GameDetails` (frozen): `bgg_id`, `name`, `alternate_names`, `year`, `is_expansion`, `image_url`,
  `thumbnail_url`, `min_players`, `max_players`, `playing_time`, `min_playtime`, `max_playtime`
  (minutes), `weight` (`averageweight`, 1 to 5), `rating` (BGG average), `designers`, `categories`,
  `description` (HTML entities decoded, tags stripped). Values BGG reports as `0` or empty
  (`yearpublished 0`, no votes yet) become `None`.
* Endpoints: `GET /xmlapi2/search?query=...&type=boardgame` (`boardgame,boardgameexpansion` with
  `include_expansions`) and `GET /xmlapi2/thing?id=...&stats=1`. The primary `<name>` is the
  title; other names are `alternate_names` (an item with no primary name falls back to its first
  name).
* **202 handling:** BGG answers `202 Accepted` when it queued a request; the client retries with
  exponential backoff inside its deadline (4 retries, 1 s base, 30 s deadline) and then raises
  `ProviderUnavailable`.
* Errors: `ProviderConfigError` (no/rejected token), `NotFound` (unknown id, or an empty `thing`
  response), `ProviderUnavailable` (network, 5xx, persistent 202), `RateLimited` (429),
  `ProviderError` (malformed XML, DTD/entity content, unexpected root, response over 2 MB).
* XML is parsed with `defusedxml` with `forbid_dtd=True`: a document that declares entities is
  refused, never expanded.

## User data (collection and plays)

For the [BGG import](../import-export.md#boardgamegeek-games-and-plays) the client also has
`await client.collection(username)` (owned base games, `list[CollectionItem]`) and
`await client.plays(username, page, mindate=None, maxdate=None)` (one page of 100, `PlaysPage`
with `BggPlay` items). Parsers: `parse_collection`, `parse_plays` (missing fields become `None`,
non-board-game plays are counted in `skipped`, an `<errors>` document or HTTP 400 is `NotFound`).
A 202 "queued" answer for a collection is retried with backoff (5 attempts), then
`ProviderUnavailable("... try again later")`. These calls are never cached and, like all of this
client, **fixture-tested only**.

## Not wired (yet)

BGG is not listed under *Settings > Sources*: that mechanism is tied to the media provider
registry, which board games do not use. The Games API (`/api/games/search-bgg`, `/from-bgg`, `/{id}/refresh-bgg`, see
[../games.md](../games.md#api)) uses `get_bgg_client(settings)` directly and maps the errors above
to HTTP statuses.
