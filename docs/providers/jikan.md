# Jikan (MyAnimeList)

Provider `jikan` reads MyAnimeList data through the unofficial [Jikan v4](https://docs.api.jikan.moe/)
REST API. No API key is needed. Module: `lumtracker.providers.sources.jikan`.

## What it provides

* Media types: `anime`, `manga`.
* Search, full details, relations, schedule dates (aired/published), and anime episode lists.
* `external_id` is the MAL id (a string). It is also published as `cross_references["mal"]`
  on every result, which lets the aggregator unify Jikan entries with AniList (whose `idMal`
  is published under the same `mal` key).

## Options

| Option | Default | Meaning |
|---|---|---|
| `sfw` | `true` | Send `sfw=true` on searches to hide adult titles. |
| `timeout_seconds` | `20` | Time allowed for one request (1-120). |
| `retries` | `2` | Extra attempts after a timeout, 429 or 5xx (0-6). |
| `deadline_seconds` | `28` | Overall budget for one call including retries (5-300). |
| `force_ipv4` | `false` | Connect over IPv4 only. Turn on when the log shows `ConnectTimeout` and the container has no working IPv6 route. |

```toml
[providers.jikan]
enabled = true
sfw     = false
```

## Slow or failing responses

Jikan is a free proxy in front of MyAnimeList and is often slow (several seconds) or answers
504/500 when MyAnimeList does not respond. A call therefore gets a generous per-request timeout
and a few retries, bounded by `deadline_seconds`. The application-wide
`aggregation.provider_timeout` (default 30 s) must stay above the deadline, otherwise the call is
cancelled from outside before its retries run, which shows up as "timed out" with no explanation.
If you still see `gave up after 28s`, MyAnimeList itself is down; try again later (successful
answers are cached for 24 hours). To wait longer, raise both values:

```toml
[aggregation]
provider_timeout = 60

[providers.jikan]
deadline_seconds = 55
```

## Diagnosing a source that times out

Set `LUMTRACKER_LOG_LEVEL=DEBUG` for per-request lines, and look for these in the log
(`docker logs lumtracker`):

| Log line | Meaning |
|---|---|
| `jikan: HTTP client for https://api.jikan.moe/v4 (timeout 20s, retries 2, deadline 28s)` | Printed at start; confirms which limits are really in effect. |
| `ConnectTimeout on GET /anime after 20.0s ... (could not open a connection: DNS, firewall or IPv6 route)` | The container cannot reach Jikan at all. See the DNS line below it and the check that follows. |
| `ReadTimeout on GET /anime ... (connected, but the server sent no answer in time)` | Jikan accepted the connection but did not answer: MyAnimeList or Jikan is overloaded or down. |
| `jikan: api.jikan.moe resolves (in 0.01s) to IPv4 [...] and IPv6 [...]` | Logged once per half hour after a network failure. A non-empty IPv6 list with no IPv6 route in the container makes connections hang. |
| `GET /anime -> 504 in 3.20s (...) headers={'server': 'cloudflare', 'cf-ray': ...} body=...` | An error answer, with the headers that show who sent it (quote the `cf-ray` when reporting to Jikan). |
| `GET /anime -> 200 in 5.80s` (INFO) | Slow but successful answers (over 3 s) are reported so you can see how slow Jikan is. |

Only the request path is logged, never the query string or any API key.

Run the built-in connectivity test inside the container to see the time spent in DNS, TCP and
HTTPS for every source, per IPv4 and IPv6 address:

```sh
docker exec lumtracker python -m lumtracker.providers.diagnose          # all sources
docker exec lumtracker python -m lumtracker.providers.diagnose jikan    # just Jikan
```

If only the IPv6 TCP lines time out, set `force_ipv4 = true` under `[providers.jikan]` (or
`LUMTRACKER_PROVIDERS__JIKAN__FORCE_IPV4=true`), or disable IPv6 for the container (`sysctls:
net.ipv6.conf.all.disable_ipv6: 1` in the compose file) or fix the host's IPv6 route.

If Jikan keeps timing out for you, each user can switch it off under *Settings > Sources* so
search and discovery skip it, and press **Test** there to see its latency or the error it
returns; see [../sources.md](../sources.md). Other users are not affected.

## Rate limits and caching

Jikan allows 3 requests/second and 60 requests/minute. The provider enforces both through a
`CompositeRateLimiter` (two sliding windows) on top of the shared HTTP client, which also
retries 429/5xx with backoff. Successful GETs are cached for 24 hours (Jikan caches about as
long itself). Persistent 429 becomes `RateLimited`; persistent 5xx/network failures (Jikan
outages are common) become `ProviderUnavailable`; a 200 body without `data` is a `ProviderError`.

## Discovery

Capabilities: all three list kinds plus recommendations. Lists and recommendations are cached for
one hour (details stay 24 hours), since charts change daily.

| Method | Endpoint |
|---|---|
| `discover(seasonal)` | `/seasons/now`, or `/seasons/{year}/{season}` when both are given. Anime only. |
| `discover(trending)` | `/top/anime?filter=airing` / `/top/manga?filter=publishing` |
| `discover(popular)` | `/top/{anime,manga}?filter=bypopularity` |
| `recommendations` | `/{anime,manga}/{id}/recommendations`, most votes first |

`limit` is capped at 25 (Jikan's maximum), `sfw` is honoured, and repeated ids (seasonal pages list
long-running shows twice) are collapsed. Recommendation entries only carry id, title, url and
cover, so they have no year or format.

## Mapping

| Jikan | LumTracker |
|---|---|
| status Finished Airing / Finished | `finished` |
| Currently Airing / Publishing | `releasing` |
| Not yet aired / Not yet published | `not_yet_released` |
| On Hiatus | `hiatus` |
| Discontinued | `cancelled` |
| anime TV / Movie / OVA / ONA / Music | `tv` / `movie` / `ova` / `ona` / `music` |
| anime Special, TV Special | `special` |
| anime CM, PV, other | `other` |
| manga Manga / Novel, Light Novel / One-shot | `manga` / `novel` / `one_shot` |
| Manhwa / Manhua | `manhwa` / `manhua` |
| Doujinshi, other | `other` |
| `score` (0-10) | `average_score` = score x 10, one decimal |
| `duration` "24 min per ep", "1 hr 55 min" | minutes (24, 115); "Unknown" gives none |
| genres + explicit_genres | `genres` |
| themes / demographics | tags (category `theme` / `demographic`) |
| studios / producers | credits `studio` / `producer` |
| manga authors / serializations | credits `author` (name flipped "Last, First" to "First Last") / `publisher` |
| title types Default / English / Japanese / Synonym | romaji / english / native / synonym |
| search hit `titles[]` (else `title`, `title_english`, `title_japanese`) | `SearchResult.titles` (romaji / english / native), see [titles.md](../titles.md) |

Relations: Sequel, Prequel, Side Story, Parent Story, Summary, Spin-Off, Character map to the
matching type; Alternative Version/Setting is `alternative`; anything else is `other`.
"Adaptation" is `adaptation` on anime (the target is the source manga) and `source` on manga
(the target is the anime). `is_adult` is true only for rating `Rx` or a Hentai genre.
The synopsis loses its trailing `[Written by MAL Rewrite]` marker.

## Limitations

* Manga have no chapter list in Jikan, so `get_units` returns `[]` for manga.
* Episode lists are fetched page by page (100 per page, capped at 50 pages).
* Search uses Jikan's default relevance ordering, capped at 25 results per call.
* Only the cover image is exposed (no banner).

## Test fixtures

The JSON under `backend/tests/fixtures/jikan/` is **hand-written** following Jikan v4's
documented response shapes, **not recorded** from the live API (the development sandbox could
not reach `api.jikan.moe`). Re-record them against the live API when possible. This includes the
discovery fixtures (`seasons_now.json`, `top_manga.json`, `recommendations_52991.json`).
