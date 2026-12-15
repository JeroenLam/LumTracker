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

## Aggregation: one `Media` per work

Open Library and Google Books describe the same book, and usually several editions of it. The
aggregation layer ([aggregation.md](aggregation.md)) turns them into **one** `Media` row per work.

**Identity.** Two search hits or provider records are the same book when they share an ISBN
(either form: an ISBN-10 and its ISBN-13 are the same edition). Without a shared ISBN they must have
compatible authors (the same first author, in either name order) and the same title, up to the
usual title rules. Years are not compared: Open Library dates the first publication and Google
Books the edition. Different volumes stay apart, because `Dune` and `Dune Messiah` score below the
threshold and the numeric and sequel markers cap the score. A local item that already owns any of
a provider's ids or ISBNs is the same work, so adding a book from either source (in either order,
or with one source down) yields one `Media`.

**Ids.** Each provider's own id is kept (`openlibrary` = work key `OL...W`, `googlebooks` = volume
id), so the item has both. ISBNs are the `isbn13` / `isbn10` external ids. Ids are scoped by media
type, so a book's ISBN never collides with another media type.

**ISBNs.** Each key (`isbn13`, `isbn10`) takes the value of the first provider that has one, in the
`edition` order below, starting with the edition that gave the page count. So the page count and
the stored ISBNs describe the same edition. A key only one provider knows is still added. When a
provider joins a work later and changes the chosen edition, the stored ISBN follows it, unless
another work already owns that number.

### Priority table

For each field group the first provider in the order that has a value wins, and gaps are filled
from the next one. Collections (titles, genres, credits, covers) are unioned in the `title` order.

| Field group | Fields | Open Library | Google Books |
|---|---|---|---|
| `title` | title, alternate titles, authors, genres, cover (and the collections) | 1st | 2nd |
| `dates` | first publish date (`start_date`) | 1st | 2nd |
| `status` | release status (both say finished) | 1st | 2nd |
| `description` | description | 2nd | 1st |
| `counts` | page count (`unit_count`) | 2nd | 1st |
| `edition` | subtitle, publisher, language, edition name; ISBNs (see above) | 2nd | 1st |
| `score` | rating (`average_score`, from Google Books' average) | n/a | only source |
| external ids | `openlibrary`, `googlebooks` | own id | own id |

The defaults are the built-in `BOOK_FIELD_PRIORITY` table in `lumtracker.aggregation.merge`. They
sit under the user's configuration, so any group can be changed:

```toml
[aggregation.field_priority]
description = ["openlibrary", "googlebooks"]   # prefer the work's own synopsis
counts      = ["openlibrary"]                  # page count from Open Library only
```

Only book providers appear in the book defaults, so other media types are unaffected by them.

### Page counts

The page count is that of the preferred source (Google Books), or Open Library's when Google Books
has none. When neither has one the counter stays free. A book's page count is that of one edition;
other printings differ, and the ISBN stored with it is the one of the edition that supplied it.

### Covers

Covers go through the normal image cache. Open Library's cover is preferred and Google Books' is
the fallback. Open Library answers a missing cover with a 1x1 GIF, which is a valid image, so the
cache **refuses** it and never stores it: the next candidate is tried, and a book keeps one cover
(the first that cached), so the API never serves the placeholder. With the cache switched off
(`aggregation.cache_images = false`) both covers are listed, Open Library's first.

### Searching

`GET /api/search?type=book&q=...` asks both sources and groups their hits, so one book is one
result with both sources listed. An ISBN query (10 or 13 digits, hyphens allowed) is asked of both
sources as an ISBN; each answer is pinned to that ISBN and only its first book hit is kept, so the
query resolves to one result.

### Refresh

Books are finished works, so their metadata and their (empty) unit list use the 30 day finished
interval, and the scheduler's stale sweep picks them up with the other finished items. Books are
fully released, so no new-unit notifications are sent. A forced refresh (`POST /api/media/{id}/refresh`,
and *Books* in Settings > Refresh source data) rebuilds the work from both sources and bypasses the
provider caches (see [scheduler.md](scheduler.md#forced-refresh-of-source-data-any-signed-in-user)).

### Limits

* Titles that differ beyond the threshold (a subtitle that only one source has, a transliteration)
  do not merge by title; a shared ISBN is needed. The ISBN-less fallback is deliberately strict.
* Authors are matched on the first name only; a book with no author list matches on title alone.
* Open Library and Google Books data is community or library data and is not checked against the
  live services here; see the provider pages.

