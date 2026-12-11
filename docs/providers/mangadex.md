# MangaDex provider

Provider id `mangadex`, manga only. Source of per-chapter data (chapter numbers and release
dates). Metadata and tracking only: chapter pages and images are never fetched.

> **Fixtures are hand-written, not recorded.** The test fixtures in
> `backend/tests/fixtures/mangadex/` were written from the public API documentation because
> the development sandbox could not reach `api.mangadex.org`. Verify against the live API
> before relying on edge cases.

## What it provides

* `search`: `GET /manga` with cover art, ordered by relevance.
* `get`: `GET /manga/{id}` with cover, author and artist.
* `get_units`: `GET /manga/{id}/feed`, one `CHAPTER` per distinct chapter number with its
  earliest `publishAt` as `released_at` (so it can drive new-chapter detection).

## Options

| Option | Default | Meaning |
|---|---|---|
| `languages` | `en` | Comma list (or list) of chapter languages (`translatedLanguage[]`). |
| `content_ratings` | `safe,suggestive` | Ratings included in search. `erotica` and `pornographic` are opt-in. Unknown values are ignored. |

The chapter feed always requests all ratings so that tracking an already-added title is not
affected by the search filter.

## Rate limiting

5 requests/second (MangaDex's documented limit) via the shared sliding-window limiter.
Responses are cached for 10 minutes; 429s are retried honouring `Retry-After`.

## Mappings

| MangaDex | LumTracker |
|---|---|
| status `ongoing` / `completed` / `hiatus` / `cancelled` | `RELEASING` / `FINISHED` / `HIATUS` / `CANCELLED` |
| originalLanguage `ja` (other) / `ko` / `zh`, `zh-hk` | format `MANGA` / `MANHWA` / `MANHUA` |
| originalLanguage `ja` / `ko` / `zh` / `zh-hk` | country `JP` / `KR` / `CN` / `HK` |
| contentRating `erotica`, `pornographic` | `is_adult` |
| tag group `genre` | `genres`; other groups (`theme`, `format`, `content`) -> `tags` (category = group) |
| `lastChapter` / `lastVolume` (plain integers only) | `unit_count` / `volume_count` |
| relationships `author`, `artist` | `AUTHOR` (main) / `ARTIST` credits |
| `links` `al`, `mal`, `kt`, `ap`, `mu`, `nu` | cross references `anilist`, `mal`, `kitsu`, `animeplanet`, `mangaupdates`, `novelupdates` (plain ids only; URLs are dropped) |

Search hits also carry `titles` (english = `en`, romaji = `*-ro`, native = the original language; the first of each wins), see [titles.md](../titles.md).

Title: `en` if present, else the first value, else the first alternative title. Titles carry
kinds: `en` -> English, `*-ro` -> romaji, original language -> native, others -> synonym.

## Limitations

* Malformed (non-UUID) ids raise `NotFound` without a network call.
* `start_date`/`end_date`/`season` are not provided (MangaDex only exposes a year); `average_score`
  and `relations` are not mapped yet.
* Chapters are deduplicated by number across scanlation groups; a null chapter number
  (oneshot) becomes chapter `0`. Non-numeric chapter numbers are skipped.
* Chapter feed pagination is capped at 40 pages of 500 (20,000 chapters) and MangaDex itself
  limits `offset + limit` to 10,000.
