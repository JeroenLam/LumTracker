# Books

Books are `Media` with `media_type = "book"`. They behave like manga but are measured in
**pages**: the one unit kind is `page` and it is a counter, never a set of rows. Books belong to
the **Read** module (see [modules.md](modules.md)). Goodreads and StoryGraph library exports can be imported as
books, see [import-export.md](import-export.md#goodreads-and-storygraph-books). This page is the domain model; the Open Library
provider is described in [providers/openlibrary.md](providers/openlibrary.md); Google Books and the
book UI are later issues of epic #67.

Like every media type and unit kind, `book` and `page` are plain strings in the database (no
CHECK constraint), so adding them needed no enum migration; only new nullable columns (below).

## Fields

| Field | Where |
|---|---|
| title, description, cover | the usual `media` columns, `titles` and `images` |
| subtitle | `media.subtitle` (new) |
| publisher | `media.publisher` (new; a plain name, not a credit) |
| language | `media.language` (new; short code such as `en`) |
| edition | `media.edition` (new; free text such as "2nd ed., hardcover") |
| published date | `media.start_date` |
| page count | `media.unit_count` |
| ISBN-10 / ISBN-13 | external ids with the provider keys `isbn10` and `isbn13` |
| authors, translators, illustrators | credits with the roles `author`, `translator` and `illustrator` |
| series name and position | relations (`prequel` / `sequel`) and a library group; no new columns |

The new columns are added by migration `0018_books` (four nullable columns, no backfill) and are
returned by `GET /api/media/{id}` (`null` for other media types).

**ISBNs** are ordinary rows of `external_id`. Ids are unique per provider *and* media type, so
the same number can never point at two books, and a book has at most one `isbn10` and one
`isbn13` (the 10 and 13 digit forms of an edition are two different provider keys on purpose).
Other providers add their own keys (`openlibrary`, `googlebooks`) the usual way.

**Series.** A series ("Dune") is a *library group* (see [groups.md](groups.md)) of the volumes,
and the order inside it comes from `prequel` / `sequel` relations between the books. The series
name and the position are therefore not stored on the book; a provider that knows them creates
the relations, and the user can group the entries by hand. There is no series UI yet.

## Progress and status

* The library entry's `progress` is the **current page**; `media.unit_count` is the page count.
  There are no `media_unit` rows for pages and no per-unit records.
* `units_out` of a book is always its page count (`library/released.py`): a book is fully
  released whatever its release status says and nothing waits. With an unknown page count it is
  `null` and the counter is free.
* Statuses are the usual ones (`planning`, `current` = reading, `completed`, `paused`, `dropped`,
  `repeating`). Setting `progress` above 0 on a planned book makes it `current`; setting it to
  the page count completes it (`completed_on` and a missing `started_on` are filled with today).
  Completing a book without a page value fills `progress` to the page count.
* Started and finished dates, repeat count, score (0-100) and notes work as for any entry.
* Labels read "212 / 480 pages" (or "212 pages" when the page count is unknown).
* A completed book is never reopened by the scheduler's "more units out" sweep.

## Everywhere else

* **Stats:** `pages_read` and `books_finished` totals, the book figures (finished per period,
  pages per period, ratings, longest and shortest, authors and genres, books in progress and the
  book recap), see [stats.md](stats.md#books) and [ui-stats.md](ui-stats.md). Books add no minutes.
* **Backup and export:** book entries round-trip like any other (`progress` is the page counter,
  `completed_units` is empty); see [import-export.md](import-export.md).
* **Calendar, release badges, notifications:** a book has no unit rows, so it has no release
  dates and never appears in them.
