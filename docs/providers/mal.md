# MyAnimeList (official API)

Provider `mal` reads anime and manga from the official
[MyAnimeList API v2](https://myanimelist.net/apiconfig/references/api/v2)
(`https://api.myanimelist.net/v2`). Module: `lumtracker.providers.sources.mal`.

It needs a **Client ID** and, exactly like TMDB without a key, is reported as disabled (with the
reason) in `GET /api/providers` and *Settings > Sources* until one is configured. It is harmless
when unconfigured: startup never fails, search and discovery never ask it, and it never shows up
as a failed source. For a key-less alternative see [jikan.md](jikan.md); both serve the same MAL
ids, so results for one work are merged, not duplicated.

## Getting a Client ID

1. Sign in at <https://myanimelist.net/apiconfig> and choose **Create ID**.
2. App type `other`; the name, description and redirect URL (any valid URL, for example
   `http://localhost`) are not used by LumTracker. No OAuth flow is needed for public reads.
3. Copy the **Client ID** (not the Client Secret, which LumTracker never uses).

```toml
[providers.mal]
client_id = "0123456789abcdef0123456789abcdef"
```

```sh
LUMTRACKER_PROVIDERS__MAL__CLIENT_ID=0123456789abcdef0123456789abcdef
```

## Options

| Option | Default | Meaning |
|---|---|---|
| `client_id` | none (required) | MAL Client ID, sent as the `X-MAL-CLIENT-ID` header. |
| `nsfw` | `false` | Include adult titles in searches and charts (`nsfw=true`). |
| `timeout_seconds` | `15` | Time allowed for one request (1-120). |
| `retries` | `2` | Extra attempts after a timeout, 429 or 5xx (0-6). |
| `deadline_seconds` | `25` | Overall budget for one call including retries (5-300). |
| `force_ipv4` | `false` | Connect over IPv4 only; see the diagnosis notes in [jikan.md](jikan.md#diagnosing-a-source-that-times-out). |

`enabled` and `priority` work as for every provider. Without an explicit `priority` this provider
uses 120, so AniList and Jikan (100) win ties when metadata is merged.

The Client ID is held as a `SecretStr`, kept out of cache keys, never returned by the API, and
scrubbed from every log line and error message. HTTP 401 becomes a `ProviderConfigError`
("MyAnimeList rejected the Client ID; check providers.mal.client_id").

## Rate limits and caching

MAL publishes no numeric limit. The provider stays conservative at 3 requests/second, and the
shared HTTP client retries 429/5xx with backoff (persistent 429 is `RateLimited`, persistent
5xx or network failure `ProviderUnavailable`). Details are cached for 24 hours, charts and
recommendations for one hour. `python -m lumtracker.providers.diagnose mal` tests connectivity
(it sends no Client ID, so an HTTP 4xx answer is expected and proves the host is reachable).

## What it provides

* Media types `anime` and `manga`. `external_id` is the MAL id (unique per media type, as with
  every provider; the database scopes it by type). It shares the `mal` id namespace with Jikan
  and AniList's `idMal`.
* Search (`GET /anime?q=`, `/manga?q=`), details, relations and release dates.
* Discovery (see [../discovery.md](../discovery.md)):

| Method | Endpoint |
|---|---|
| `discover(seasonal)` | `/anime/season/{year}/{season}` (running season when none given), sorted by members. Anime only. |
| `discover(trending)` | `/anime/ranking?ranking_type=airing`. Anime only. |
| `discover(popular)` | `/{anime,manga}/ranking?ranking_type=bypopularity` |
| `recommendations` | the public `recommendations` field of `/{anime,manga}/{id}`, most votes first |

## Mapping

| MAL | LumTracker |
|---|---|
| `status` finished_airing / finished | `finished` |
| currently_airing / currently_publishing | `releasing` |
| not_yet_aired / not_yet_published | `not_yet_released` |
| on_hiatus / discontinued | `hiatus` / `cancelled` |
| anime `media_type` tv / movie / ova / ona / music | `tv` / `movie` / `ova` / `ona` / `music` |
| special, tv_special | `special` |
| cm, pv, other; `unknown` | `other`; none |
| manga manga / novel / one_shot / manhwa / manhua | `manga` / `novel` / `one_shot` / `manhwa` / `manhua` |
| doujinshi, oel | `other` |
| `title` | the main title and the `romaji` title |
| `alternative_titles.en` / `.ja` / `.synonyms` | `english` / `native` / `synonym`; the first two also fill `SearchResult.titles`, so the title-language setting ([../titles.md](../titles.md)) works before a work is added |
| `mean` (0-10) | `average_score` = mean x 10, one decimal |
| `num_episodes` / `num_chapters` | `unit_count` (MAL's `0` means unknown and becomes none) |
| `num_volumes` | `volume_count` |
| `average_episode_duration` (seconds) | `unit_duration_minutes` |
| `start_date` / `end_date` | `start_date` / `end_date` (only full `YYYY-MM-DD` dates) |
| `start_season` | `season` / `season_year` |
| `genres` | `genres` (MAL v2 mixes genres, themes and demographics here) |
| `rating` rx, `nsfw` black, Hentai genre | `is_adult` |
| `studios` | credits `studio` |
| manga `authors` (first + last name) / `serialization` | credits `author` / `publisher` |
| `main_picture` (`large`, else `medium`) | cover image |
| `synopsis` | description, minus a trailing `[Written by MAL Rewrite]` |

Relations (`related_anime`, `related_manga`): sequel, prequel, side story, parent story
(also "full story"), summary, spin-off and character map to the matching type; alternative
version/setting is `alternative`; anything else is `other`. "Adaptation" is `adaptation` on
anime (the target is the source manga) and `source` on manga (the target is the anime).

## Limitations

* No episode or chapter lists: `get_units` returns `[]` (MAL's public API has none). Only counts
  are known. Jikan supplies anime episode lists when both are enabled.
* Search needs at least three characters (MAL answers HTTP 400 to less); shorter queries return
  nothing without a request. Result `limit` is capped at 100 for search, 500 for charts.
* No manga trending chart (MAL has no "publishing" ranking), and no seasonal chart for manga.
* `/anime/suggestions` is OAuth-only and not used; "similar works" come from the public
  `recommendations` detail field instead.
* The broadcast slot (`broadcast`) is requested but LumTracker has no field for it; it is not
  stored. Only the cover image is exposed. No producers, themes or demographics as separate tags.
* MAL list import/export uses the XML export files, not this API ([../import-export.md](../import-export.md)).

## Test fixtures

The JSON under `backend/tests/fixtures/mal/` is **hand-written** from MyAnimeList API v2's
documented response shapes, **not recorded** from the live API (the development sandbox could not
reach `api.myanimelist.net`). Re-record them against the live API when possible; in particular
confirm which status MAL answers for an invalid Client ID (the provider treats HTTP 401 as
"rejected"; any other 4xx surfaces as a generic provider error).
