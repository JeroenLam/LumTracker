# MangaUpdates

Provider `mangaupdates` reads manga from [MangaUpdates](https://www.mangaupdates.com) through its
public REST API (`https://api.mangaupdates.com/v1`). Module:
`lumtracker.providers.sources.mangaupdates`.

Its job in LumTracker is the **latest released chapter** of a manga that is still running. For
those, AniList and MyAnimeList leave the chapter count empty and MangaDex only sets `lastChapter`
once a series has finished, so without it there is no released-chapter number for `units_out`, the
*behind* badges ([library.md](../library.md#values)) or the Home page. The number feeds
`lumtracker.library.released` (see [Latest chapter](#latest-chapter) below).

> **Unverified against the live API.** The development sandbox could not reach
> `api.mangaupdates.com`. The response shapes the provider reads, and the JSON under
> `backend/tests/fixtures/mangaupdates/`, are **hand-written** from the documented API and
> **not recorded**. Parsing is deliberately defensive (every field is optional), but before relying
> on it re-record the fixtures and confirm in particular: the `latest_chapter` field of
> `GET /series/{id}`, the request body of `POST /releases/search` (`search_type` is the least
> certain part) and the `chapter` / `volume` text of release records. A failing release search only
> costs the date and decimals (see below).

## No key needed

The public read endpoints need no key or login, so the provider is **enabled by default** and
appears under *Settings > Sources*, where each user can switch it off for themselves
([../sources.md](../sources.md)). Switching it off per user affects search and discovery only; the
scheduled refresh still asks it for the works that have a MangaUpdates id (the server
configuration, `providers.mangaupdates.enabled = false`, switches it off entirely).

## What it provides

* Media type `manga` only. `external_id` is the numeric **series id** the API uses, as a string
  (large integers such as `15180124327`). The website writes the same number in base 36 in its URLs
  (`/series/pb3dh4i/...`); that short form is converted when it shows up as a MangaDex link
  (`mu`), never stored. The id namespace is `mangaupdates` (its own; it is not shared with another
  provider).
* `search`: `POST /series/search`. Format comes from the series type (`Manga`, `Manhwa`, `Manhua`,
  `Novel`), so a light novel with the same name is not matched to a manga.
* `get`: `GET /series/{id}`: title and associated titles (as synonyms), description (HTML
  stripped), cover, genres, authors and artists, status, year. Status text such as
  `110 Chapters (Ongoing)` maps to `releasing`; `(Complete)` to `finished` (and then the chapter
  count becomes `unit_count`); hiatus and cancelled/discontinued map to their statuses.
* `latest_chapter` (capability `has_latest_chapter`): see below.
* No chapter list (`get_units` is empty) and no relations: related series are not followed, so
  adding one manga never pulls in a franchise.

## Latest chapter

`latest_chapter(external_id)` returns `LatestChapter(number, released_at, releases)`:

* **`number` is the highest chapter number seen**, never a row count. MangaUpdates lists releases
  per scanlation group, so the same chapter appears several times and gaps are common. The number
  is the larger of the series record's `latest_chapter` and the highest number in the release list
  (`POST /releases/search`, filtered by series id).
* Decimals such as `12.5` are kept for display; only the whole part counts towards the released
  total ([library.md](../library.md#values)).
* Chapter `0`, numbers below 1, one-shots, extras and volume mentions (`Vol.3`) are ignored.
  Ranges and lists (`10-11`) count every number; trailing notes (`12 (end)`) are dropped.
* `released_at` is the earliest release date of that chapter, else the series' `last_updated`.
  `releases` keeps the ten newest distinct chapters with dates.
* If the release search fails, the series number is still returned (no decimals, a coarser date).

**Volume-restart numbering.** Some series restart chapter numbers in every volume (chapter 1 of
volume 1 and chapter 1 of volume 2). When the release list shows the same chapter number in more
than one volume, no single number is trustworthy, so the provider **declines** (`None`) and the
MangaDex fallback is used. This depends on the release records carrying a volume; a series whose
volume-restart releases carry no volume cannot be told apart and will report its highest per-volume
number. That is a known limit.

## How it is used

* **Finding the id.** MangaDex links (`mu`) give an exact id; otherwise the usual title
  matching applies ([../aggregation.md](../aggregation.md#identifying-the-same-work)): similar
  title, compatible year and format, and the full title set must still match after fetching.
* **Priority.** For the new field group `latest_chapter` MangaUpdates is preferred over MangaDex
  whatever their merge priorities (override with `aggregation.field_priority`). Its metadata
  priority is low (130), so it only fills gaps in titles, genres or covers that AniList, MangaDex or
  Jikan leave.
* **Fallback.** When MangaUpdates has no match (or declines), MangaDex answers with the highest
  chapter number of its feed (`/manga/{id}/feed`, newest first, one entry per number, in the
  configured languages). With no match anywhere nothing changes.
* **Storing.** Number, source and date go to `media.latest_chapter`, `latest_chapter_source` and
  `latest_chapter_at` (migration `0016`). A source reporting a lower number than the stored one
  does not replace it, so a fallback never drags the count down while MangaUpdates is down; the
  same source reporting less is taken as a correction.
* **Refreshing.** Through the existing scheduler jobs (`refresh_airing`, `refresh_stale`) at the
  units clock of the refresh policy (hourly while releasing); there is no extra job. Responses are
  cached for 30 minutes, so frequent runs do not become frequent requests.

The UI shows it as `ch. 1123 (MangaUpdates, 2 days ago)` next to the behind badge on manga cards
and rows and as *Latest chapter* on the media page; the API exposes `latest_chapter`,
`latest_chapter_source` and `latest_chapter_at` on media summaries and the media detail.

Out of scope: using MyAnimeList forum "Chapter N Discussion" threads as a cross-check (weak signal,
needs title parsing).

## Options

| Option | Default | Meaning |
|---|---|---|
| `timeout_seconds` | `15` | Time allowed for one request (1-120). |
| `retries` | `2` | Extra attempts after a timeout, 429 or 5xx (0-6). |
| `deadline_seconds` | `25` | Overall budget for one call including retries (5-300). |

`enabled` and `priority` work as for every provider (default priority 130).

```toml
[providers.mangaupdates]
enabled = true
timeout_seconds = 20
```

Keep `aggregation.provider_timeout` above `deadline_seconds`, as for [Jikan](jikan.md).

## Rate limits and caching

MangaUpdates does not publish a numeric limit. The provider stays at **one request per second**
and sends a descriptive `User-Agent` (`LumTracker (self-hosted anime/manga tracker; ...)`). One
refresh of a series costs two requests (series record and release search). Search results are
cached for an hour, series and release data for 30 minutes. 429 and 5xx are retried with backoff
(`Retry-After` honoured); a persistent 429 is `RateLimited`.
`python -m lumtracker.providers.diagnose mangaupdates` tests connectivity.

## Mapping

| MangaUpdates | LumTracker |
|---|---|
| `series_id` | `external_id` (numeric string) |
| `title` / `associated[].title` | title and `english` title / `synonym` titles |
| `type` Manga / Manhwa / Manhua / Novel | format `manga` / `manhwa` / `manhua` / `novel` (other types: `other`); country `JP` / `KR` / `CN` |
| `status` ongoing / complete / hiatus / cancelled | `releasing` / `finished` / `hiatus` / `cancelled` |
| `N Chapters (Complete)` | `unit_count` |
| `genres[].genre`; `Adult`, `Hentai` | `genres`; `is_adult` |
| `authors[]` type Author / Artist | `author` (main) / `artist` credits |
| `image.url.original`, else `thumb` | cover image |
| `latest_chapter`, release `chapter` / `volume` / `release_date` | `LatestChapter` |

## Limitations

* Unverified against the real API (see the box at the top).
* Volume-restart numbering is detected only through the release list (see above).
* Chapter numbers are whatever MangaUpdates (or its scanlation groups) publish: a series that
  numbers its chapters differently from the official release reports that numbering.
* A new chapter is not announced as a "new unit" notification: only chapter *rows* from a unit
  provider (MangaDex) do that. The latest chapter raises the released total, the behind badge and
  reopens a completed entry, nothing more.
