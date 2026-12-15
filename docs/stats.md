# Stats

`GET /api/stats` returns statistics for the signed-in user's library (code in
`backend/src/lumtracker/stats/`). Other users' data is never included.

## Query

| Parameter | Meaning |
|-----------|---------|
| `year`    | Optional calendar year (UTC, 1900-2200). Omit for all time. |
| `type`    | Optional media type (`anime`, `manga`, `movie`, `series`). Scopes every figure below (totals, activity, statuses, media types, genres, studios, authors, scores, years, recap) to that type. Omit for the whole library. |
| `module`  | Optional (`watch`, `read`, `games`). Scopes **everything**, `categories` and the `media_types` counts included, to the module's media types (see [Module-scoped APIs](modules.md#module-scoped-apis)). A `type` outside the module gives an empty result. |

## Response

* `totals`: library entries in scope, episodes/films watched, chapters read, pages read, minutes
  watched, the mean score (0-100 scale, scored entries only) and `books_finished`.
* `media_type`: the `type` filter that was applied (null for all).
* `categories`: one item per media type with `entries`, `units` (episodes, films and chapters
  consumed), `minutes` and `mean_score`, scoped by `year` but **not** by `type`, so the All view
  can show the split and the type picker keeps its tabs.
* `activity`: units consumed per period. With `year`: twelve months (`YYYY-MM`, zero-filled).
  Without: one point per year (`YYYY`).
* `statuses`, `media_types`: counts for every status / type (including zeros).
* `genres`, `studios`, `authors`: top ten by number of library entries (ties by name). Studios
  are `studio` credits, authors are `author` credits.
* `scores`: ten buckets `"1"`..`"10"` (0-10 is bucket 1, 11-20 bucket 2, ..., 91-100 bucket 10).
* `books`: the book figures, always present and empty when no books are in scope (see
  [Books](#books)).
* `available_years`: years with any activity (of the filtered type), newest first, for the year picker.
* `recap`: only with `year`: titles completed that year, top genre, highest rated entry in
  scope, busiest month, and `books` (the book recap).

## How consumption is counted

For each library entry:

1. If it has per-unit progress rows (`unit_progress`, created by integrations, imports of unit
   data or "mark watched"), each row whose `completed_at` falls in the period is one unit. Its
   runtime is the unit's `duration_minutes`, falling back to the media's
   `unit_duration_minutes`, else 0.
2. Otherwise the entry's `progress` counter is a lump sum (`unit_duration_minutes` per unit),
   dated by `completed_on`. All time: always counted. With `year`: only when `completed_on` is
   in that year.

Chapters come from `chapter` units (or `progress` of manga); episodes and films are counted
together. Volumes are not counted.

An entry is **in scope** for a year when it has unit progress in the year, or its `started_on`
or `completed_on` is in the year. Status, type, genre, studio, author, score and the mean score
use the in-scope entries (all entries when no year is given).

## Limitations

* Lump-sum progress has no per-day history: a long-running entry's whole counter lands on its
  completion date, and entries without `completed_on` appear only in the all-time view.
* Years are UTC.
* Runtime is zero for media without any known duration.

Watch time is shown as days, hours and minutes (`3d 4h 12m`, 1440 minutes per day, zero units
omitted, `0m` for nothing) everywhere on the page.

See [ui-stats.md](ui-stats.md) for the page.

## Books

Book entries count **pages**, not chapters: `totals.pages_read` is the sum of the page counters
(`progress`) of the books in the period and `categories[].units` includes them. Books add nothing
to `chapters_read`, `episodes_watched` or `minutes_watched`, and the book figures have no minutes
at all. The stats page shows the "Pages read" tile for the book type (and in the all-types view
once a page has been read). See [books.md](books.md).

**Finished** means status `completed` with `completed_on` in the period (the same date the counters
use; all time: every completed book, dated or not). `totals.books_finished` counts them.

`books` (`mean_rating` and the others are over the finished books unless stated):

* `activity`: one point per period with `finished` (books completed in it) and `pages` (the page
  counter consumed in it, dated like the counters). With `year`: twelve months, zero-filled. All
  time: one point per year from the first to the last year with activity, zero-filled.
* `rating_distribution`: ten buckets of the scores of finished books; `mean_rating` is their mean
  (0-100 scale, scored books only).
* `longest` / `shortest`: finished books with a known page count (`unit_count`), ties decided by
  the stored title, then the id. `{media_id, title, pages}`, or null.
* `average_pages`: mean page count of the finished books with a known count (one decimal).
* `top_authors` / `top_genres`: top ten over the finished books. Only `author` credits are authors
  (translators and illustrators are not); each book counts a name once.
* `reading_count` and `currently_reading`: books with status `current` or `repeating` in scope,
  most recently updated first, at most ten, with `progress`, `pages` and `pages_left` (null when
  the page count is unknown). Nothing is listed for a year in which the book had no activity.

`recap.books` (with `year`): `finished`, `top_genre` and `highest_rated` over the finished books of
the year, and `busiest_month`, the month with the most pages read (null when there are none).

A type other than `book` leaves the book figures empty, and a module without books (Watch) too.

**Limitation:** the pages of a book still being read have no completion date, so they count only in
the all-time view; a book in progress is in the year view only when it had activity in that year.
