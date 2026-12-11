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
| `GET` | `/api/library/stats` | Counts, mean score, consumption totals |

Adding media that LumTracker has never seen is the search API's job (#14); this API works
on media already in the database.

## Listing

`media_type`, `status`, `genre` (case-insensitive), `q` (matches the display title and every
alternative title; `%` and `_` are literal), `sort` (`title|updated|added|score|progress`),
`descending` (defaults to ascending for `title`, descending otherwise), `limit` (1–200,
default 50) and `offset`. Unscored entries always sort last, and ties break on id so paging
is stable. The response is `{items, total, limit, offset}`.

## Values

* **Score** is 0–100, the canonical scale; the UI maps it to stars or 10-point displays.
* **Progress** counts episodes/chapters/movies; **progress_volumes** counts volumes.
* `null` clears `score`, `notes`, dates and `progress_volumes`; it is ignored for
  `status`, `progress` and `repeat_count`.

## Coherence rules

Anything sent explicitly in a request wins over the automatic behaviour below.

* Progress above a known unit/volume count is rejected (`400`).
* First progress while `planning` moves the entry to `current` and sets `started_on`.
* Reaching the last unit completes the entry and sets `completed_on`.
* Setting `completed` fills progress up to the known count and sets both dates.
* `completed_on` before `started_on` is rejected.
* A rejected update changes nothing.

## Marking units

`POST /api/library/{id}/units` takes **exactly one** of `unit_ids` or `through_number`
("everything up to and including N", restricted to `kind` if given, otherwise to episodes,
chapters and movies), plus `completed` (default `true`; `false` un-marks). It is
idempotent, reports how many units changed, and recomputes `progress`/`progress_volumes`
from the per-unit records. Per-unit records are what the Jellyfin/Plex integrations write
(`source`), so manual and synced progress agree.

## Stats

`total`, `by_status` (every status present, zero-filled), `by_type`, `mean_score` (unscored
entries excluded), `units_consumed` per type and `minutes_watched` (progress × unit
duration, excluding manga).
