# Title language

Many works are stored under their Japanese (romaji) title. Each user picks which title of a work
is shown, and the server applies the choice everywhere it renders a title. Code:
`backend/src/lumtracker/titles.py` (pure helper), `backend/src/lumtracker/preferences/` (storage
and API). UI: *Settings > Display*, see [ui-settings.md](ui-settings.md).

## The preference

`title_language`, per user. The default is **`english`**, also for users that existed before the
setting did (no row means the default, so migration `0013` needs no backfill).

| Value | Shows | Falls back to |
|---|---|---|
| `english` (default) | the English title | the romaji title, then the stored main title |
| `romaji` | the romaji title | the stored main title |
| `native` | the title in the original script | the stored main title |
| `default` | the stored main title (`Media.title`, what the best provider called it) | - |

Synonyms are aliases, not translations, and are never chosen automatically. Blank or
whitespace-only titles are ignored and titles are trimmed; when a work has several titles of one
kind the first stored one wins.

## API

| Endpoint | Meaning |
|---|---|
| `GET /api/me/preferences` | `{"title_language": "english"}` (defaults for anything never set) |
| `PATCH /api/me/preferences` `{"title_language": "native"}` | Store the choice and return the preferences. Unknown values: `422`, nothing changes. Omitted fields are untouched. |

Storage is a small key/value table, `user_preference(user_id, key, value)` (migration `0013`,
primary key `(user_id, key)`, rows removed with the user), so later per-user settings need no
schema change. There is no `CHECK` constraint; values are validated in code. A stored value the
code no longer knows reads as the default.

## Where the choice is applied

`display_title(titles, main_title, preference)` is the single function that decides. Every
response below uses it, so `title` is always the title *in the caller's language*, and
`original_title` (where present) is the stored one:

| Response | Field |
|---|---|
| `GET /api/library`, `GET /api/library/{id}`, entry edits, unit marking | `media.title` / `media.original_title` |
| `GET /api/media/{id}` | `title`, `original_title`, related works `relations[].media.title`; `titles[]` still lists every stored title with its kind (the UI shows them as *Also known as*) |
| `GET /api/library/franchises`, `GET /api/media/{id}/franchise` | entries and parts, and the group / franchise `title` (the first part's title) |
| `GET /api/search`, `GET /api/discover` (including `because`) | result `title` / `original_title`, `because.title` |
| `GET /api/calendar`, `GET /api/feed/new` | `media.title` |
| `GET /api/calendar.ics` | event summaries and descriptions, in the **feed owner's** language (the token identifies the user; nobody is signed in) |
| `GET /api/stats?year=` | the recap's `highest_rated.title` |
| `POST /api/library/{id}/relink` | the `target` summary (also for `dry_run`) |
| `GET/POST /api/automation/rules` | `media_title`, and the default rule name |
| `POST /api/import/preview` | `media_title` of matched works and conflicts (the title from the uploaded file stays as written) |
| Automation `notify` messages | `$title` in the rule owner's language |

Deliberately **not** localised:

* *Channel notifications without a rule* (`handle` on the event bus) are server-wide, not per
  user, so they use the stored title. Automation `notify` is sent once per event to the
  server's `rules_only` channels; with several users it uses the language of the user whose rule
  fires first.
* *Matching against external systems* (Sonarr/Radarr search, Jellyfin/Plex matching, the
  `MediaRef.title` handed to integrations) always uses the stored title and aliases: it is a
  lookup key, not display text.
* The native backup export (`GET /api/export`) keeps the stored title so a round trip is exact.
* `sources[].title` in a search result is that provider's own title.

## Search results before a work is added

A provider's search hit (`SearchResult`) carries `titles`: its English, romaji and native titles
as the provider returned them. Mapping per provider:

| Provider | english | romaji | native |
|---|---|---|---|
| AniList | `title.english` | `title.romaji` | `title.native` |
| Jikan | `titles[]` type `English`, else `title_english` | `titles[]` type `Default`, else `title` | `titles[]` type `Japanese`, else `title_japanese` |
| MyAnimeList (`mal`) | `alternative_titles.en` | `title` | `alternative_titles.ja` |
| MangaDex | `altTitles` / `title` code `en` | code `*-ro` | the work's `originalLanguage` code |
| TMDB | the translated `title` / `name` (in the configured `language`) | - | `original_title` / `original_name` when it differs |

For MangaDex and TMDB this is the same classification the details mapping already uses, so a
result and the stored work agree. An untranslated TMDB hit (no `title`) is not claimed to be
English.

`ResultOut` merges the alternates of all the sources of one result in provider priority order, so
the preferred provider's English title wins, then applies the fallback chain above. A result for a
work LumTracker already stores uses the **stored** titles instead, so it reads exactly like the
same work in the library.

## Sorting

`GET /api/library?sort=title` (and the grouped `GET /api/library/franchises?sort=title`) orders by
the *displayed* title. It is done in SQL, as `lower(coalesce(<correlated subquery per title kind in
the fallback chain>, media.title))` (`library.service.displayed_title_expr`), not in Python on one
page, because `limit`/`offset` pagination must stay exact over the whole library. A test checks
that the SQL and `display_title` never disagree. Ties break on the entry id as before. The
`q` search matches every stored title regardless of the preference.

## Testing without the network

The sandbox cannot reach AniList, MyAnimeList (Jikan), MangaDex or TMDB. Provider mapping tests
(`backend/tests/test_titles_providers.py`) replay hand-written responses from `tests/fixtures/` or
inline through `httpx.MockTransport`; they are not recordings of the live APIs.
