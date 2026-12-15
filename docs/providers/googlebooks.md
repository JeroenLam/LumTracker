# Google Books

Provider `googlebooks` reads books from the public [Google Books API v1](https://developers.google.com/books/docs/v1/using)
(`https://www.googleapis.com/books/v1`). Module: `lumtracker.providers.sources.googlebooks`. Media
type `book` only (Read module, see [../books.md](../books.md)). It is the richer of the two book
sources: descriptions, page counts, categories, publisher and ISBNs that Open Library often lacks.

> **Unverified against the live API.** The development sandbox could not reach
> `www.googleapis.com`. The JSON under `backend/tests/fixtures/googlebooks/` is **hand-written**
> from the documented response shapes, not recorded. Before relying on it, re-record the fixtures
> and confirm in particular the cover `zoom` behaviour, the exact body and status Google uses for
> an exhausted keyless quota (403 vs 429) and that `GET /volumes/{id}` answers 404 for an unknown id.

## Key (optional)

The API works **without a key** at a low shared quota (enough for personal use, but a busy
installation or a shared outbound IP can hit it). An API key raises the quota. It is optional, so
the provider is enabled by default and appears under *Settings > Sources*, where each user can
switch it off for themselves ([../sources.md](../sources.md)).

```
LUMTRACKER_PROVIDERS__GOOGLEBOOKS__API_KEY=...
```

or `[providers.googlebooks] api_key = "..."` in `config.toml`. Create a key in the Google Cloud
console (enable the *Books API*, then *Credentials > API key*). The key is sent as the `key`
query parameter, kept out of cache keys and **scrubbed from log lines and error messages**.
Another option, `language` (for example `nl`), is sent as `langRestrict` to limit search results
to that language.

Errors: HTTP 429 becomes `RateLimited` (with a hint to set a key when none is configured); HTTP
403 or 401 (invalid or restricted key, quota exhausted) becomes `ProviderConfigError` naming
`providers.googlebooks.api_key`; an unknown volume id is `NotFound`.

## Search

`search` calls `GET /volumes?q=...&printType=books&maxResults=<limit, at most 40>`.

* Plain text searches title, author and more.
* A query that is an ISBN-10 or ISBN-13 (hyphens and spaces allowed) becomes `isbn:<digits>`.
* Google's operators (`intitle:`, `inauthor:`, ...) are passed through unchanged.
* Hits without an id or title are skipped; no hits is an empty list.

Each hit carries title, year, cover, description (as text), authors, ISBN-10/13 and a link to the
Google Books page. Authors and ISBNs are what aggregation uses to match a hit with the same book at
Open Library ([../books.md](../books.md)).

## Details

`get` calls `GET /volumes/{id}`; the external id namespace is `googlebooks` (the volume id).

| Google Books | LumTracker |
|---|---|
| `title` | title (and an English or native title entry by `language`) |
| `subtitle`, `publisher`, `language` | `media.subtitle`, `media.publisher`, `media.language` |
| `authors` | `author` credits (people, main, de-duplicated) |
| `publishedDate` | `start_date`; `YYYY` and `YYYY-MM` become the first day of the year or month; status `finished`, or `not_yet_released` for a future date |
| `description` | description; HTML (`<p>`, `<br>`, `<b>`, entities) turned into plain text |
| `industryIdentifiers` | `isbn10` / `isbn13` as `cross_references`, stored as external ids ([../books.md](../books.md)) |
| `pageCount` (else `printedPageCount`) | `unit_count`; `0` or missing is `None` |
| `categories` | genres: `"Fiction / Science Fiction / General"` is split on `/`, `General` dropped, duplicates removed |
| `imageLinks` | cover: the largest link; `http` forced to `https`, `&edge=curl` removed, thumbnails (tiny) fetched at `zoom=2` |
| `averageRating` (0-5) | provider `average_score` (x20, 0-100), never the user's score |

Not mapped: `seriesInfo` (it names the series but not the other volumes' ids, so no
`prequel`/`sequel` relations can be built; group a series by hand), translators and illustrators
(the API has no roles), and `edition` (not provided). There are no per-page units
(`has_units` is false): a book's page count is only a total.

## Behaviour

Shared HTTP client: descriptive generic `User-Agent`, retry with backoff, overall deadline, a
2 requests per second limit, response cache (search 30 minutes, volumes 6 hours; bypassed by a
forced refresh). `python -m lumtracker.providers.diagnose googlebooks` tests the connection.
