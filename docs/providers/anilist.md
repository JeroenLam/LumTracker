<!-- _note: the test fixtures in backend/tests/fixtures/anilist are hand-written to AniList's
documented GraphQL schema. They were NOT recorded from the live API (the sandbox they were
written in could not reach graphql.anilist.co). Re-record them once from a networked machine. -->

# AniList provider

Anime and manga metadata from [AniList](https://anilist.co) via its public GraphQL API
(`POST https://graphql.anilist.co`). No API key is needed for reads.

* Provider id: `anilist` (`ExternalId.provider`), display name "AniList"
* Media types: `anime`, `manga`
* Capabilities: per-unit data (anime episodes only) and airing schedule
* Code: `backend/src/lumtracker/providers/sources/anilist.py`

## Options

```toml
[providers.anilist]
enabled = true
priority = 10
rate_limit_per_minute = 90   # default; AniList documents 90 requests/minute
```

Environment: `LUMTRACKER_PROVIDERS__ANILIST__RATE_LIMIT_PER_MINUTE=60`. A value that is not a
positive integer raises `ProviderConfigError`.

## Rate limits and caching

Requests go through the shared client: a sliding-window limiter (90/min by default), retries
with backoff on 429/5xx (honouring `Retry-After`), and a 10 minute in-memory cache of query
results. Exhausted retries surface as `RateLimited` / `ProviderUnavailable`.

## Operations

| Method | Query |
|---|---|
| `search` | `Page(perPage: limit) { media(search, type, sort: SEARCH_MATCH) }` |
| `get` | `Media(id, type)` with titles, tags, studios, staff, relations, external links |
| `get_units` | anime: `Media.airingSchedule` (paginated, 50 per page) |
| `discover` | `Page(perPage) { media(type, sort, isAdult: false [, season, seasonYear]) }`; `seasonal` and `popular` sort `POPULARITY_DESC`, `trending` sorts `TRENDING_DESC`. Seasonal is anime only (defaults to the current season). |
| `recommendations` | `Media(id, type) { recommendations(sort: RATING_DESC) { nodes { rating mediaRecommendation } } }`; net-negative ratings and removed works are dropped |

An unknown id (HTTP 404 or `data.Media == null`) is `NotFound`; a response with `errors` and
no data is a `ProviderError`.

Discovery results are mapped exactly like search hits; see [discovery](../discovery.md).
Adult works are excluded from the lists.

## Mapping

| AniList | LumTracker |
|---|---|
| `title` romaji > english > native | `title` (search and details); all three plus `synonyms` in `titles` |
| `description` | HTML tags stripped, `<br>` becomes a newline, entities decoded |
| `status` FINISHED / RELEASING / NOT_YET_RELEASED / CANCELLED / HIATUS | `ReleaseStatus` of the same name |
| `format` TV, TV_SHORT, MOVIE, SPECIAL, OVA, ONA, MUSIC, MANGA, NOVEL, ONE_SHOT | `MediaFormat` of the same name; unknown values become `other` |
| `format` MANGA + `countryOfOrigin` KR / CN | `manhwa` / `manhua` |
| `startDate`, `endDate` | `date` only when year, month and day are all known, else `None` |
| `season`, `seasonYear` | lowercase `season` (`fall`), `season_year` |
| `episodes` (anime) / `chapters` (manga) | `unit_count` |
| `volumes`, `duration` (anime) | `volume_count`, `unit_duration_minutes` |
| `averageScore` | `average_score` (already 0-100) |
| `tags` | name, category, rank, adult flag; spoiler tags are dropped |
| `coverImage.extraLarge` (fallback `large`), `bannerImage` | `cover`, `banner` images |
| `studios` | company credit: `studio` for animation studios, else `producer`; `is_main` from `isMain` |
| `staff` roles containing "Story" / "Original Creator" / "Art" | person credit `author` / `artist` (other roles ignored) |
| `idMal` | `cross_references["mal"]` |
| `externalLinks` | `mangadex`, `anidb`, `ann` ids when the URL carries one |

Relations: `ADAPTATION`, `SOURCE`, `PREQUEL`, `SEQUEL`, `SIDE_STORY`, `SPIN_OFF`,
`ALTERNATIVE`, `SUMMARY`, `CHARACTER` map to the same-named types, `PARENT` to
`parent_story`, everything else to `other`. Each relation carries the target's media type.

## Units

`get_units` for anime returns one `UnitInfo` per episode: scheduled episodes carry their
`airingAt` as an aware UTC datetime; when `episodes` is larger than the schedule the remaining
numbers are added without a date. Manga returns `[]`.

## Limitations

* AniList has **no chapter list** for manga, so `get_units` is empty there (MangaDex covers it).
* The airing schedule only exists for releasing/upcoming shows; finished shows usually return
  few or no dated episodes, only undated fillers up to `episodes`.
* Episode titles are not available.
* Search hits carry all three titles (`SearchResult.titles`: romaji, english, native) so the user's [title language](../titles.md) applies before a work is added.
* Titles are not language-tagged beyond the fixed romaji/english/native scheme.
* The discovery fixtures (`discover_*.json`, `recommendations_*.json`) are hand-written from the
  documented GraphQL schema, not recorded: the development sandbox has no network access.
