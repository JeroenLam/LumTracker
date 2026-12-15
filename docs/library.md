# Library API

A user's library links them to media items. Everything is scoped to the signed-in user:
another user's entry answers `404`, never `403`, so ids do not leak.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/library` | List with filters, title search, sorting, pagination |
| `POST` | `/api/library` | Add a known media item (`media_id`) |
| `GET` | `/api/library/{id}` | One entry plus `completed_unit_ids` |
| `PATCH` | `/api/library/{id}` | Edit status, score, progress, dates, notes |
| `DELETE` | `/api/library/{id}` | Remove from the library (media is kept) |
| `POST` | `/api/library/{id}/units` | Bulk mark units consumed / un-consumed |
| `PUT` | `/api/library/{id}/seasons/{season}/score` | Rate one season (0-100) |
| `DELETE` | `/api/library/{id}/seasons/{season}/score` | Remove a season's score |
| `POST` | `/api/library/{id}/seasons/{season}/units` | Mark a whole season watched / unwatched |
| `POST` | `/api/library/{id}/relink` | Fix a wrong match: point the entry at another work |
| `GET` | `/api/library/stats` | Counts, mean score, consumption totals |

`GET /api/library`, `/api/library/franchises`, `/api/groups/library` and `/api/library/stats` take an optional `module` (`watch`, `read`, `games`) that narrows them (and the stats counts) to that module's media types; a `media_type` outside the module gives an empty result and an unknown module a 422. See [Module-scoped APIs](modules.md#module-scoped-apis).

Adding media that LumTracker has never seen is the search API's job (#14); this API works
on media already in the database.

## Listing

`media_type`, `status`, `hide_completed` (leave completed entries out; ignored when `status` is set), `genre` (case-insensitive), `q` (matches the display title and every
alternative title; `%` and `_` are literal), `sort` (`title|updated|added|score|progress`),
`descending` (defaults to ascending for `title`, descending otherwise), `limit` (1–200,
default 50) and `offset`. Unscored entries always sort last, and ties break on id so paging
is stable. The response is `{items, total, limit, offset}`.

`media.title` is shown in the user's [title language](titles.md) (`media.original_title` is the
stored title) and `sort=title` orders by that displayed title, in SQL, so paging stays exact.

## Values

* **Score** is 0–100, the canonical scale; the UI maps it to stars or 10-point displays.
* **Progress** counts episodes/chapters/movies (for a book: the current page, see [books.md](books.md)); **progress_volumes** counts volumes.
* **Units out.** Progress is measured against the units that are *out now*, not the announced
  total. Every `media` summary carries both `unit_count` (announced, may be ahead or unknown)
  and `units_out`; clients use `units_out` for "3 / 12" labels and progress bars (falling back
  to `unit_count` when it is `null`). It is computed by `lumtracker.library.released`, the one
  definition:
  * counted rows are the media's units of its own kind (episodes for anime and series,
    chapters for manga, the film itself for movies), whole numbers only (`12.5` extras are
    ignored) and, when the media has real seasons, without the specials (season 0);
  * a row is out when its `released_at` is unknown or not in the future;
  * `finished` media: everything is out (`unit_count`, else the rows);
  * otherwise the number of rows that are out; with no rows at all, the announced `unit_count`
    (or `null` when that is unknown too);
  * books are always fully released: `units_out` is the page count (`unit_count`), whatever
    the release status says, and nothing ever waits (see [books.md](books.md));
  * manga only: a stored **latest chapter** (`media.latest_chapter`, from MangaUpdates or else
    MangaDex, see [providers/mangaupdates.md](providers/mangaupdates.md)) raises that to at least
    its whole part (`12.5` counts as 12; chapter 0 is ignored) for media that is not `finished`,
    and replaces the announced count when there are no rows. It is the highest chapter *number*,
    never a count of rows, because releases repeat per scanlation group and have gaps. A
    `finished` media keeps its announced count and uses the latest chapter only when nothing else
    is known. Media summaries and the media page also carry `latest_chapter`,
    `latest_chapter_source` and `latest_chapter_at` (manga only, otherwise `null`).
* `null` clears `score`, `notes`, dates and `progress_volumes`; it is ignored for
  `status`, `progress` and `repeat_count`.

## Coherence rules

Anything sent explicitly in a request wins over the automatic behaviour below.

* Progress above a known unit/volume count is rejected (`400`).
* First progress while `planning` moves the entry to `current` and sets `started_on`.
* Reaching the last unit completes the entry and sets `completed_on`.
* Setting `completed` fills progress up to the units out and sets both dates.
* When more units come out than a `completed` entry has consumed (a new episode airs, or a
  scheduled release date passes), the [scheduler](scheduler.md#jobs) moves it back to `current`
  (16/16 completed becomes 16/17 watching; manga use the same `current` status, shown as
  reading). `completed_on` and `repeat_count` are left as they were, the same as when a user
  moves an entry back by hand; finishing again sets a new `completed_on`. Entries that already
  consumed everything that is out, and entries in other statuses, are never touched. For
  `finished` media this only happens when a counted unit was stored after the entry was last
  updated, so corrections to old data do not reopen completed entries. Reaching the last unit
  still completes an entry only against the announced `unit_count`, as before: catching up
  with a show that is still airing leaves it `current`.
* `completed_on` before `started_on` is rejected.
* A rejected update changes nothing.

## Marking units

`POST /api/library/{id}/units` takes **exactly one** of `unit_ids` or `through_number`
("everything up to and including N", restricted to `kind` if given, otherwise to episodes,
chapters and movies), plus `completed` (default `true`; `false` un-marks). It is
idempotent, reports how many units changed, and recomputes `progress`/`progress_volumes`
from the per-unit records. Per-unit records are what the Jellyfin/Plex integrations write
(`source`), so manual and synced progress agree.

## Season scores

A series can be rated per season on top of the overall `score`. `GET /api/library/{id}`
(and every endpoint returning an entry detail) carries `season_scores`, a list of
`{season_number, score}` sorted by season (`season_number` 0 is the specials; scores use the
canonical 0-100 scale, shown through the usual 0.5-10 display helpers in the UI).

* `PUT /api/library/{id}/seasons/{season}/score` with `{"score": 0-100}` creates or replaces
  the score and returns the entry detail. `404` when the entry is not yours or the media has
  no unit in that season, `422` for an out-of-range score.
* `DELETE /api/library/{id}/seasons/{season}/score` removes it (`204`, idempotent).

Season scores are stored in `library_season_score` (unique per entry and season, cascade
deleted with the entry, `CHECK` 0-100; migration `0014`). They never change the overall
score, and stats (`mean_score`) ignore them. Backups include them (see
[import-export.md](import-export.md)).

## Season summaries

Series whose episodes are split into real seasons (some episode has `season_number > 0`) carry
`seasons` on every entry response: the library list, `GET /api/library/franchises` and the entry
detail returned by the other endpoints. Each item is `{season_number, unit_count,
completed_count, state, score, year}`:

* `unit_count` / `completed_count` count episodes, chapters and movies of that season that are
  out now (volumes are ignored; a season with nothing out yet is left out); `completed_count` comes from the per-unit records of the calling user.
* `state` is `not_started` (nothing watched), `watching` or `completed` (all watched).
* `score` is the [season score](#season-scores) or `null`; `year` is the earliest known release
  year in the season or `null`.
* Seasons are sorted ascending with the specials (`season_number` 0) last. Media without a real
  season (anime, manga, films, series that only have specials) get an empty list.

Summaries are computed for a whole page with three batched queries, whatever its size, and only
ever from the caller's own entries.

`POST /api/library/{id}/seasons/{season}/units` with `{"completed": true|false}` (default `true`)
marks every episode of that season (`0` = specials) consumed or un-consumed through the same
service as [Marking units](#marking-units), so counters, status and dates follow the usual
coherence rules. It answers `{changed, entry}` like the bulk endpoint, `404` for someone else's
entry or a season the media does not have, `422` for a negative season.

## Behind and next release

Library list/detail, franchise and group-member entries carry three additive fields, filled
by `attach_derived` in a constant number of batched queries (the same as `units_out`, whatever
the page size, and only from the caller's own progress):

* `behind` (on the entry): `media.units_out` minus the units the user completed, never
  negative; `null` when `units_out` is unknown. Media with real seasons count the completed
  units of the real seasons only (specials ignored, as in `units_out`); the rest use the entry's
  `progress` counter (manga chapters, anime episodes, films).
* `media.airing`: `true` while `release_status` is `releasing`.
* `media.next_release` = `{released_at, unit_number, season_number}`: the earliest unit of the
  media's own kind dated in the future (UTC; whole numbers only, specials ignored for seasoned
  media; `season_number` 0 when seasonless), or `null` when no future date is known (undated
  rows and past dates never count). It comes from `released.next_releases_for`.

Plain `MediaSummary` use (search, calendar, relations) has `airing` but `next_release: null`.

## Stats

`total`, `by_status` (every status present, zero-filled), `by_type`, `mean_score` (unscored
entries excluded), `units_consumed` per type and `minutes_watched` (progress × unit
duration, excluding manga).

## Fixing a wrong match (re-linking)

`POST /api/library/{id}/relink` makes the entry point at a different work while keeping
everything the user recorded (status, score, notes, dates, repeat count, progress).

Body: the target as either `media_id` (already in LumTracker) or `provider` + `external_id`
+ `media_type` (materialised through the aggregation service, like adding by reference),
plus optional `merge` and `dry_run` (both default `false`).

* The target must be a different work of the **same media type** (`400` otherwise).
* The whole operation, including materialising the target, runs in one transaction: any
  failure leaves the entry and the catalogue exactly as they were.
* The old `Media` row is not touched: other users may track it and `ExternalId` rows stay
  unique per work. Other users' entries are never affected; the entry is addressed like
  every other library call (someone else's entry answers `404`).
* **Per-unit progress** is remapped by unit identity `(kind, season_number, number)`. Consumed
  units with no counterpart on the target are returned in `unmapped_units` (never dropped
  silently). The `progress` / `progress_volumes` counters are kept but clamped to the
  target's known unit/volume count (`progress_clamped`), so counter-only progress survives.
* **Merging**: if the user already tracks the target, the call answers `409` unless
  `merge` is `true`. A merge folds the entry into the existing one (which survives; the
  other is deleted): per-unit progress is the union (earlier date wins), `progress`,
  `progress_volumes` and `repeat_count` take the larger value, `score` and `status` come
  from the existing entry unless it has no score / is still `planning`, `started_on` is the
  earlier date, `completed_on` the later, and differing notes are concatenated.
* `dry_run` changes nothing and returns the same report (`entry` is `null`);
  `requires_merge` tells the UI to ask for confirmation before sending `merge`.

The response holds `merged`, `requires_merge`, `source_media_id`, `target` (a media
summary), `target_entry_id`, `units_mapped`, `unmapped_units`, `progress_before`,
`progress_after`, `progress_clamped` and the resulting `entry`. The media page offers this as
**Wrong match?**: it searches the providers, previews with `dry_run` and confirms.
