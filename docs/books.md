# Books

Books are `Media` with `media_type = "book"`. They behave like manga but are measured in
**pages**: the one unit kind is `page` and it is a counter, never a set of rows. Books belong to
the **Read** module (see [modules.md](modules.md)). Goodreads and StoryGraph library exports can be imported as
books, see [import-export.md](import-export.md#goodreads-and-storygraph-books). The providers are described in
[providers/openlibrary.md](providers/openlibrary.md) and [providers/googlebooks.md](providers/googlebooks.md).
This page covers adding and tracking books, then the domain model behind them.

Like every media type and unit kind, `book` and `page` are plain strings in the database (no
CHECK constraint), so adding them needed no enum migration; only new nullable columns (below).

## Adding a book

**From a search.** Open **Read > Search** (`/read/search`) and search by title, author or ISBN
(10 or 13 digits, hyphens allowed). Open Library and Google Books are both asked, and hits for the
same book are shown as one result. Use **Add** on the result to put it in your library, then set its
status, page counter and dates in *Your library* on the book page. Google Books is optional: it works
without a key at a low quota, and a key raises the quota (see
[providers/googlebooks.md](providers/googlebooks.md)).

**By hand.** When no provider knows the book, use **Can't find it?** under the book results and
choose *Add a book manually*. The form is prefilled with your search text. The fields and the ISBN
rules are listed under [Manual books](#manual-books). A manual book has no provider data to refresh,
so it keeps what you typed.

**Tracking pages.** A book's progress is its current page. In *Your library* type the page in
*Current page* and press Enter (or *Set page*), or use *+1* and *+10*. Going past the last page
stops there. *Mark finished* sets the last page and the status *completed*. A book with no known page
count has no upper limit, so you can count pages as you go. The library shows the position as "Page
212 of 480" and the stats count the pages you read (see [Everywhere else](#everywhere-else)).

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
returned by `GET /api/media/{id}` (`null` for other media types). Migration `0019` adds
`media.source` (see [Manual books](#manual-books)).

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
* Labels read "Page 212 of 480" (or "Page 212" when the page count is unknown); see [UI](#ui).
* A completed book is never reopened by the scheduler's "more units out" sweep.

## UI

The Read module (`/read/*`, see [frontend.md](frontend.md#read)) shows books next to manga.

* **Library** (`/read/library`): one type chip per Read type (Manga, Books). A book card shows its
  authors (`by Frank Herbert`, the `author` credits only, never director or studio) and a meta
  line of year and publisher (`1965 · Chilton Books`). Progress reads "Page 212 of 480" with the
  progress bar measured in pages (`aria-valuenow` is the page). Manga keep their chapter
  progress. A book has no chapter language or release badges.
* **Book page** (`/read/media/:id`; `/media/:id` and `/watch/media/:id` redirect to it). The
  header holds the cover (on top in the mobile layout), title, subtitle, *In your library*, and
  the facts: authors, publisher, year, language (named, e.g. "English"), edition, pages and the
  ISBN-13 / ISBN-10 with a *Copy* button each. Then, in order: *Description*, *Genres*,
  *Also known as*, *Credits* (translators and illustrators; authors are in the header),
  *Sources* (Open Library and Google Books, linked, with a *Book data from ...* attribution line),
  *Your library*, *Groups* (series) and *Related*. There is no units list, no integrations, no
  Where to watch and no franchise panel for books. *Refresh now* (forced refresh) and *Wrong
  match?* are the same as for other media.
* **Your library** (`features/media/BookProgress.tsx`): a *Current page* number input (Enter or
  *Set page*), *+1* and *+10*, and *Mark finished*. The page is clamped to `0..page count` (any
  page is allowed while the count is unknown), *+1* and *+10* stop at the last page, and *Mark
  finished* sends the last page and `status: completed`. The bar and the position text update
  from the saved entry. Below it the usual form holds status, score, repeat count, started and
  *Finished* dates and notes; the progress field is replaced by the counter.
* **Continue** (home): a book card shows "Page 120 of 340" and the next page ("Page 121").
* **Search** (`/read/search`): book results show their authors ("by Frank Herbert") and year.
  Search results carry `authors` from the providers (`ResultOut.authors`).
* **Mobile**: the page is accordions (the *Genres* and *Your library* sections start open), with
  44px targets; the page counter's buttons wrap on narrow screens.

The API additions behind the UI: `MediaSummary` (library lists, the continue cards and the groups
endpoints) gained `authors` (author names) and `publisher`, and search `ResultOut` gained
`authors`. Other book fields come from `GET /api/media/{id}` as above.

## Everywhere else

* **Stats:** `pages_read` and `books_finished` totals, the book figures (finished per period,
  pages per period, ratings, longest and shortest, authors and genres, books in progress and the
  book recap), see [stats.md](stats.md#books) and [ui-stats.md](ui-stats.md). Books add no minutes.
* **Backup and export:** book entries round-trip like any other (`progress` is the page counter,
  `completed_units` is empty); see [import-export.md](import-export.md).
* **Calendar, release badges, notifications:** a book has no unit rows, so it has no release
  dates and never appears in them.

## Manual books

A book no provider knows can be added by hand. It is an ordinary `Media` (`book`, finished, page
counter) with **`source = manual`** (`media.source`, `NULL` for everything the providers supplied).

**Create:** `POST /api/media/manual` (signed in; any user, like provider adds, since media is shared).

| Field | Rule |
|---|---|
| `title` | required, trimmed, at most 512 characters |
| `subtitle`, `publisher`, `edition` | optional text (512, 256, 256 characters) |
| `authors` | optional list of names; trimmed, repeats and blanks dropped; at most 20; stored as `author` credits |
| `year` | optional, 1 to 9999; stored as `start_date` = 1 January of that year |
| `language` | optional short code (`en`, `pt-BR`), stored lower case |
| `page_count` | optional integer of 1 or more; stored as `unit_count` (the page counter's length) |
| `description` | optional, at most 20 000 characters |
| `cover_url` | optional `http` or `https` URL; cached through the image pipeline (see below) |
| `isbn10`, `isbn13` | optional; hyphens, spaces and an `ISBN` label are cleaned; the check digit must be right and the two must describe the same edition |
| `media_type` | `book` (the default). Other types answer `422` ("only supported for books for now") |

The answer is `201` with `{id, media_type, title, warnings}`. Add the book to a library with
`POST /api/library` and that `id` (or from the book page's *Your library* panel), then track pages
as for any book.

* **ISBNs** are stored as the `isbn10` / `isbn13` external ids, both forms when one can be derived
  (every ISBN-10 has an ISBN-13; a `978` ISBN-13 has an ISBN-10). A number that already belongs to a
  book answers **`409`** with the existing book in `error.details.media_id`, and nothing is created.
  The check covers both forms, so an ISBN-10 typed for a book already stored as ISBN-13 is a duplicate
  too. The UI shows *Open the existing book* for this answer.
* **Covers:** the URL goes through the image cache with its usual checks (SSRF guard, size limit,
  image sniffing and the 1x1 placeholder refusal). A cover that cannot be saved is a **warning** in
  `warnings`, and the book is created without it. With the cache switched off the URL is kept.
* **Refresh:** a manual book is never refreshed from providers. `POST /api/media/{id}/refresh`
  answers `409`; the bulk *Books* refresh and the scheduler skip it, and a direct call to the
  aggregation refresh is a no-op.
* **Linking later:** the mismatch fixer (`POST /api/library/{entry_id}/relink`, *Wrong match?* on
  the book page) moves the entry to a provider's book and keeps its page counter. The manual book
  itself is left as it was.
* **UI:** the *Read* search page shows *Can't find it?* under book searches (and any Read search
  with no tab chosen). *Add a book manually* opens the form, prefilled with the search text: a full
  screen sheet on phones, with 44px controls. Page count and ISBN messages are the server's. A
  successful add opens the book with a confirmation; the book page shows *Added by hand* in its facts
  and has no *Refresh now*.
* **Backups** carry the book facts (`source` and `book` on the media of the entry; see
  [import-export.md](import-export.md#manual-books)). A restore onto the same installation reuses a
  manual book with the same title, authors and page count; one that no ISBN or twin finds is created.

## Editing metadata

`PATCH /api/media/{id}/book` edits the metadata of any book, manual (`source = manual`) or
provider-sourced (issue #121). Signed in; any user, like the other media endpoints. Media is shared,
so a book is not "yours" to edit alone. `404` for an unknown media, `422` when the media is not a
book.

Every field is optional. An omitted field is unchanged; a field sent as `null` or blank clears it
where the field allows that:

| Field | Rule |
|---|---|
| `title` | cannot be cleared (`422`). The English title row follows the edit, so the English preference shows it too |
| `subtitle`, `publisher`, `language`, `edition`, `description` | `null` or blank clears; same limits and cleaning as the manual add |
| `authors` | the full list: replaces the author credits (repeats and blanks dropped, at most 20). `[]` or `null` clears them. The order of the names is not kept (the API lists credits in storage order) |
| `year` | `start_date` becomes 1 January of that year; `null` clears it |
| `page_count` | `unit_count`; `null` clears it |
| `isbn10`, `isbn13` | one edition: sending either rewrites the pair from what was sent (the other form is derived, as in the manual add), and `null` clears both. A number another book owns is `409` with its `media_id`, and nothing is written |
| `cover_url` | cached through the image pipeline (as a manual cover); `null` removes the cover. A cover that cannot be saved is `422` with the reason, and the book is unchanged |
| `reset` | a list of field names to hand back to the providers (see below) |

The answer is the book's detail (`MediaDetailOut`, the same shape as `GET /api/media/{id}`). Every
check runs before anything is written, so a refused request changes nothing.

**Pinning.** A field the request *changes* is pinned: its name is added to `pinned_fields` on the
detail. A value sent unchanged is not pinned, so a client that sends the whole form back pins
nothing. The names are `title`, `subtitle`, `publisher`, `language`, `edition`, `description`,
`year`, `page_count`, `authors`, `isbn10`, `isbn13` and `cover`. The aggregation refresh
(`AggregationService._persist`, see `backend/src/lumtracker/aggregation/pins.py`) keeps a pinned
field's stored value: the credits, the ISBN external ids and the covers that are pinned are not
overwritten; everything else is refreshed as before. Pins are also kept for a manual book, where
they only record what the user changed (for the UI's *edited* mark).

**Reset.** `reset` removes the names from `pinned_fields` and hands the field back to the providers:

* For a provider-sourced book the refresh runs in the same request (as the forced refresh does).
  If the providers cannot answer, the fields stay handed back and the answer is `502` with the
  reason; `POST /api/media/{id}/refresh` retries.
* For a manual book `reset` is `422`: there is no provider to hand the field to.
* A name that is not pinnable is `422`, and a field cannot be edited and reset in one request.

`422` also covers an invalid value, with the same messages as the manual add.

**In the UI.** The book's media page has an *Edit details* action (any book, manual or provider-sourced).
The form is prefilled from the book, and saving sends only the fields that changed: an unchanged field is
not sent, so it is not pinned, and a cleared clearable field is sent as `null`. Authors are one row per
name, each with its own remove button, and an empty row is dropped. Changing either ISBN sends the pair.
A `409` on an ISBN shows the existing book as a link; a `422` shows its message next to the field (the
cover, for a cover that cannot be saved) and keeps the form open. A field the providers still own shows
an *edited* mark (its pin is in `pinned_fields`), with a *Reset to provider data* action that sends
`reset` for that field; a `502` from that reset is shown next to the field. A book added by hand has
neither the mark nor the action, and the form says why: there is no provider value to return to. The
form is a full-screen sheet on a phone, with Save and Cancel kept at the bottom.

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

