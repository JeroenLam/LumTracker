# Open Library

Provider `openlibrary` reads **books** from [Open Library](https://openlibrary.org), a free and
open catalogue, through its public JSON API. Module:
`lumtracker.providers.sources.openlibrary`. Media type `book` (the Read module,
[../books.md](../books.md)).

> **Unverified against the live API.** The development sandbox could not reach
> `openlibrary.org`. The response shapes the provider reads, and the JSON under
> `backend/tests/fixtures/openlibrary/`, are **hand-written** from the documented API and **not
> recorded**. Parsing is defensive (every field is optional), but before relying on it re-record
> the fixtures and confirm in particular: the `fields=` list accepted by `/search.json`, the
> `isbn:` query, the shape of `/works/{id}/editions.json` (`entries`, `languages`, `isbn_10`,
> `isbn_13`, `number_of_pages`, `publishers`, `contributions`, `series`), and the redirect and
> delete records of merged works.

## No key needed

Open Library needs no key or login, so the provider is **enabled by default** and appears under
*Settings > Sources*, where each user can switch it off for themselves
([../sources.md](../sources.md)); *Test* searches for `dune`. Requests send the User-Agent
`LumTracker (self-hosted book tracker)` (no personal data) and go through the shared HTTP client
(retry with backoff, deadline, 24 hour response cache, `bypass_caches`). They are limited to
**one request per second**, which keeps a refresh well inside what Open Library asks of API users.

Options (`[providers.openlibrary]`): `timeout_seconds` (15), `retries` (2), `deadline_seconds`
(25) and `language` (`eng`; the preferred edition language as an ISO 639-2 code).

## What it provides

* `external_id` is the **work** key (`OL893415W`), not an edition. The id namespace is
  `openlibrary`. A work that Open Library has merged into another still resolves (one redirect is
  followed) and keeps the id that was asked for; a deleted work is `NotFound`.
* `search`: `GET /search.json?q=...&fields=...&limit=...` (fields include `isbn`). Hits carry the
  authors and the ISBNs of the work, which aggregation uses to match them with Google Books hits
  ([../books.md](../books.md)). Hits are works with title, authors
  (first three, as the description), first publish year and the cover (medium size,
  `covers.openlibrary.org/b/id/{cover_i}-M.jpg`). A query that is an **ISBN** (10 or 13 digits,
  hyphens and spaces allowed, optional `ISBN` prefix) is searched as `q=isbn:...`. Duplicate works
  in one answer are dropped; hits without a work key are skipped.
* `get`: three kinds of request, in this order:
  1. `/works/{id}.json`: title, subtitle, description (text or `{value}`; the `----------`
     footer Open Library appends is cut), first publish date, subjects, cover ids, author keys.
  2. `/works/{id}/editions.json` (first 50): the **best edition** supplies the page count, ISBNs,
     publisher, language and edition name.
  3. `/authors/{key}.json` for at most five authors (`name`, else `personal_name`).
* Mapping:

| Field | Source |
|---|---|
| `unit_count` | `number_of_pages` of the best edition (`None` when it has none; values of 0 or above 20 000 are ignored) |
| `cross_references` | `isbn13` and `isbn10` of the best edition, stored as external ids ([../books.md](../books.md)) |
| `start_date` | the work's `first_publish_date`, else the edition's `publish_date` (a bare year becomes 1 January) |
| `genres` | subjects, trimmed and de-duplicated, without `place:` / `person:` style tags, library bookkeeping tags (`In library`, `Accessible book`, ...) and very long phrases, at most 10 |
| `credits` | authors (role `author`, main) and edition contributions written `Name (Translator)` / `Name (Illustrator)` |
| `images` | cover, large (`-L.jpg`), from the work, else the edition; missing or `-1` ids give none |
| `subtitle`, `publisher`, `language`, `edition` | work or edition subtitle; first publisher; ISO 639-2 mapped to a short code (`eng` -> `en`); `Edition name, Format` |
| `release_status` | `finished` |

The extra `subtitle`, `publisher`, `language` and `edition` fields on `MediaDetails` are merged
like other scalar fields (the `title` priority group) and stored on the `media` columns of the
same name.

### Choosing the edition

Deterministic, first difference wins: language equals the preferred one (an edition without a
language beats a foreign one; `language` option, default `eng`), has a page count, has an ISBN-13,
has an ISBN-10, has a publisher, then the lowest edition key. The order Open Library lists them
in therefore never changes the result. A work whose editions all lack pages simply has no page
count and the counter stays free ([../books.md](../books.md)).

### Failures that cost only detail

* A failing editions request (5xx, 404, malformed) leaves the details without pages, ISBNs,
  publisher and language.
* A failing author lookup skips that author.
* An unknown work is `NotFound`; 429 and 5xx are retried by the shared client and end as
  `RateLimited` or `ProviderUnavailable`.

## Series

Open Library has no addressable series object (an edition may carry a free-text `series` such as
`Dune Chronicles (1)`), so **no relations are created**. The series text of the chosen edition is
appended to the description (`Series: Dune Chronicles (1)`). Users can group volumes by hand
([../groups.md](../groups.md)).

## Limits

* No discovery, recommendations, units or schedule.
* The page count is that of one edition; other editions differ.
* Open Library data is community made: descriptions, subjects and dates can be missing or odd.
