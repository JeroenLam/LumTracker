# Import and export

`lumtracker.portability` moves a user's library in and out: MyAnimeList XML, AniList (JSON
file or username), a native JSON backup, and the book libraries of Goodreads and StoryGraph
(CSV exports, see [below](#goodreads-and-storygraph-books)). A BoardGameGeek user's collection and plays can be
imported into [Games](games.md) ([below](#boardgamegeek-games-and-plays)). Every route requires authentication and is scoped
to the signed-in user; another user's import job answers `404`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/export` | Download the native backup (`lumtracker-YYYY-MM-DD.json`) |
| `POST` | `/api/import/preview` | Dry run: parse and match, write nothing |
| `POST` | `/api/import/commit` | Start importing in the background (`202` + job) |
| `POST` | `/api/import/backup` | Restore an uploaded backup synchronously (no preview, no job) |
| `GET` | `/api/import/jobs/{id}` | Job state, counters and the final report |
| `GET` | `/api/import/bgg/status` | Whether the BoardGameGeek token is configured |
| `POST` | `/api/import/bgg/preview` | BoardGameGeek dry run (JSON body) |
| `POST` | `/api/import/bgg/commit` | Start the BoardGameGeek import (`202` + job; poll the jobs route) |

Preview and commit take either `multipart/form-data` (`source`, `file`, and for commit
`on_conflict`, `skip_unmatched`) or JSON `{"source": "anilist", "username": "...", ...}`.
`source` is `mal`, `anilist`, `backup`, `goodreads` or `storygraph`. A file is required for
`mal`, `backup`, `goodreads` and `storygraph`; AniList takes either a file or a username, not
both.

## Formats

### MyAnimeList XML

The anime and manga list exports (`<myanimelist>` with `<anime>`/`<manga>` items). Import
each list separately; a file with both is also accepted.

| MAL field | LumTracker |
| --- | --- |
| `series_animedb_id` / `manga_mangadb_id` | external id `mal` (per media type) |
| `my_status` (text or `1,2,3,4,6`) | status; `my_rewatching`/`my_rereading` = 1 turns *Watching/Reading* into *repeating* |
| `my_score` 0-10 | score 0-100 (`0` = unrated, nothing stored) |
| `my_watched_episodes` / `my_read_chapters` | progress |
| `my_read_volumes` | volume progress (manga) |
| `my_start_date` / `my_finish_date` | dates; `0000-00-00` and partial dates mean "none" |
| `my_comments` | notes |
| `my_times_watched` / `my_times_read` | repeat count |

Safety: the XML is read with `defusedxml`, incrementally. **Any DTD or entity declaration is
rejected** (XXE, billion laughs), so such files fail with `422`.

### AniList

* A JSON file in the shape of a GraphQL `MediaListCollection` response (optionally wrapped in
  `data`), a `{"lists": [...]}` or `{"entries": [...]}` object, or a bare list of entries.
  Custom lists are skipped and entries de-duplicated by media id.
* By username: the public anime and manga lists are read through the AniList provider (the
  shared HTTP client, so its rate limit, retries and timeouts apply). AniList itself
  converts scores to 0-100.

Scores are normalised to 0-100 using the user's score format when the file carries it
(`POINT_100`, `POINT_10_DECIMAL`, `POINT_10`, `POINT_5`, `POINT_3`); without one, values up to
10 are read as a 10-point scale and a warning is added. Both the AniList id and `idMal` are
used for matching. Partial dates are ignored.

### Goodreads and StoryGraph (books)

Library exports of the two book services, read as CSV. The format is detected from the header
row: a file that is neither, or that is the other service's export than the `source` sent
(the wizard has one entry per service), is refused with `422` and a message that says which
format it is. A UTF-8 byte-order mark is dropped, quoted cells may span lines (reviews), and
a gzip-compressed file is accepted. Nothing in the file is evaluated.

* **Goodreads:** *Import and export*, then *Export Library* under *My Books*; the CSV is
  prepared on that page and downloaded from it.
* **StoryGraph:** request the data export from your account settings; the CSV is sent by
  e-mail.

| Goodreads | StoryGraph | LumTracker |
| --- | --- | --- |
| `Exclusive Shelf`: `read` / `currently-reading` / `to-read` | `Read Status`: `read` / `currently-reading` / `to-read` / `did-not-finish` / `paused` | status: `read` → *completed*, `currently-reading` → *current*, `to-read` → *planning*, `did-not-finish` → *dropped*, `paused` → *paused* |
| `My Rating` (0-5) | `Star Rating` (0-5 in quarter steps) | score = stars × 20; `0` or blank is unrated (nothing stored); above 5 is clamped with a warning |
| `Date Read` (finished books) | `Last Date Read` (finished books) | `completed_on`; a finished book without a date keeps none |
| — (no start date) | first range's start in `Dates Read` (`2023/01/05-2023/02/03`) | `started_on`; a single date in `Dates Read` is a finish, not a start |
| `Read Count` N | `Read Count` N | `repeat_count` = N − 1 (the first read is not a repeat); `0` for N ≤ 1 |
| `Number of Pages` (finished books) | — | `progress` = page count when finished (blank: the media's page count is used on commit); other statuses `0`, as neither export has a page position |
| `My Review` and `Private Notes` (blank line between) | `Review` | `notes` |
| `ISBN13`, `ISBN` (`="978..."` is unwrapped) | `ISBN/UID` | external ids `isbn13` / `isbn10` when the check digit is valid; an invalid or non-ISBN value (an Amazon id, say) is ignored with a warning |
| `Title`, `Author`, `Additional Authors` | `Title`, `Authors` | matching only (authors are not stored separately); a `(Series, #n)` part of the title is dropped for the search |
| `Date Added`, `Bookshelves`, `Publisher`, `Year Published`, ... | `Date Added`, `Format`, `Tags`, ... | not imported |

**Rows.** A row without a title is *unmatched* ("no title"). A book listed twice (the same
ISBN-13 or ISBN-10, or the same title and first author) is kept once, the first row wins, with
a warning. Blank lines are skipped. The upload and entry limits are the usual ones.

**Matching.** Each book is looked up in order: its ISBN-13, then its ISBN-10, at Open Library
and then Google Books (whichever are enabled); then its title with its first author, through
the same providers. A title hit counts only when the title matches (case, punctuation, a
parenthesised series and a subtitle after a colon are ignored) and, when the provider reports
credits, one of the file's authors has the same surname. The first hit becomes a provider
reference and is fetched like any other media. A book already in the local database is matched
locally first and is never searched. No hit makes the book *unmatched* with the reason "not
found by ISBN or by title and author at Open Library, Google Books" (a provider error is added
to the reason). **Unlike the other sources, the dry run calls the book providers** (searches,
and details for title hits), because a match cannot be known without them; it still writes
nothing. At most 1 000 books without a local match are searched per import
(`BOOK_MAX_LOOKUPS`); the rest are *unmatched* with a reason, and the preview warns. Commit
repeats the searches.

Conflict policies, the progress job and the report work exactly as for the other sources.

> **Unverified against the live services.** The development sandbox cannot reach Goodreads,
> StoryGraph or the book providers. The exports are hand-written fixtures
> (`backend/tests/fixtures/portability/goodreads_library.csv` and `storygraph_library.csv`);
> check an import with a small export first.

### Native backup

```json
{"format": "lumtracker-backup", "version": 5, "exported_at": "...",
 "entries": [{"media": {"media_type": "anime", "title": "...", "format": "tv",
                        "external_ids": [{"provider": "anilist", "media_type": "anime", "external_id": "154587"}]},
              "status": "current", "score": 90, "progress": 7, "progress_volumes": null,
              "repeat_count": 0, "started_on": null, "completed_on": null, "notes": null,
              "completed_units": [{"kind": "episode", "season_number": 0, "number": 1,
                                   "source": "manual", "completed_at": "..."}],
              "season_scores": [{"season_number": 1, "score": 80}]}]}
```

Backups also carry a `groups` array (see [groups.md](groups.md#backup-and-restore)).
Backups of `version` 2 and later also carry a `games` section (see below), version 3 carries its play groups too, version 4 each game's kind, and version 5 each game's Steam app id. Documents with a newer `version` are refused. Restoring is exact: values that are `null` in
the backup clear the field. Consumed units are matched by `(kind, season, number)`; units the
local media does not have are skipped with a warning. `season_scores` (optional, absent in
older backups, which still import) holds the per-season scores: a restore with `overwrite`
makes the entry's season scores exactly the backup's, `merge-newer-progress` only adds seasons
that have no score yet, and `skip` leaves existing entries alone.

#### Versioning

`version` is 1 for backups made before the Games module, 2 for Games, 3 since play groups (issue
#90), 4 since game kinds (issue #91) and 5 since Steam app ids (issue #92). A reader accepts every version up to its own, so version 1 files
(no `games` key) still import and leave Games data untouched; a version 2 file restores everything except
play groups (there are none in it, so every play restores untagged); a version 3 file restores everything
except kinds: a game that is new on this build restores as a `board` game, and a game that already exists
keeps its kind (the file says nothing about it). A version 4 file restores everything on a build that knows
version 4. A version 4 file has no Steam ids, so its games keep none. A newer file on an older build is refused with `422`. The export endpoint has no module filter: everything
the user has is exported, and `games` is `null` when there is no Games data.

#### Games section

```json
"games": {
  "games":   [{"key": "g1", "name": "Azul", "bgg_id": 230802, "year": 2017, "image_url": "...",
               "kind": "board", "min_players": 2, "max_players": 4, "playing_time_minutes": 45, "weight": 1.8,
               "designers": [], "categories": [], "source": "bgg", "notes": null, "archived": false}],
  "players": [{"key": "p1", "name": "alice", "colour": null, "archived": false, "is_me": true}],
  "groups":  [{"key": "pg1", "name": "Friends", "colour": "#336699", "archived": false}],
  "plays":   [{"game_key": "g1", "played_at": "2026-12-01T20:00:00Z", "duration_minutes": 50,
               "location": null, "notes": null, "cooperative": false, "group_key": "pg1",
               "results": [{"player_key": "p1", "score": 80, "rank": 1, "is_winner": true, "team": null}]}]
}
```

Keys (`g1`, `p1`, `pg1`, ...) are local to the document, never database ids; keys of games, players
and groups must be unique (a duplicate makes the file invalid, `422`). `groups` and a play's
`group_key` are version 3 (absent in version 2 files); `steam_app_id` is version 5 (absent in older files; a restore matches a game by Steam id, then BGG id, then name, and never drops an id the local game has); `kind` is version 4 (absent in older files, see
[Versioning](#versioning)) and must be `board`, `video`, `web` or `other` (anything else makes the file
invalid, `422`); a play without `group_key`, or with `null`,
is untagged. A `group_key` that names no group of the document restores the play untagged with a
warning; the play itself is kept. Winners are stored as they
are (also for cooperative plays: every result carries the shared outcome) and are not
re-derived on restore. The restore reports `games` counts in the commit report
(`games_created/updated/skipped`, the same for `players_`, `groups_` and `plays_`, and `plays_invalid`);
the preview has `games_to_create`, `games_existing`, and so on.

Matching on restore:

* Games by `bgg_id`; without a match by name ignoring case (a game with a different BGG id
  is a different game, even with the same name).
* Players by name ignoring case. The `is_me` player becomes the importing user's own player
  (created if needed; a player already named like the user is promoted), whatever its name.
* Play groups by name ignoring case; a missing group is created. Only `overwrite` changes an
  existing group's colour and archive flag, `merge-newer-progress` only fills a missing colour.
* Plays by game, `played_at` and the set of players, so restoring the same backup again
  creates nothing. A play's group follows the policy: `overwrite` sets it to the backup's group
  (or none), `merge-newer-progress` only tags a play that has no group, and `skip` changes nothing.

Conflict policies (the same `on_conflict` as the library): `skip` creates what is missing and
changes nothing that exists; `overwrite` sets games, player colour/archived flag and plays
(fields, scores, ranks, winners) to the backup's values; `merge-newer-progress` only fills
blanks (never flips archived flags or winners). Plays that refer to a missing game or player,
repeat a player, or break the play rules (see [games.md](games.md#rules)) are skipped with a
warning and counted as `plays_invalid`; they never abort the restore. The Games section is
restored in one transaction after the library. The upload limits below apply, and each of the
three lists counts against the 20 000 entry limit.
### Manual books

A book added by hand (see [books.md](books.md#manual-books)) is exported with `media.source = "manual"`
and a `book` block (subtitle, authors, publisher, year, language, edition, page count and
description); its ISBNs are the usual external ids. On restore a manual book is matched by its ISBN
first, then by its title, authors and page count (a book already here is reused, so a restore
never duplicates it). When nothing matches it is **created** from the `book` block (no provider
lookup, no cover), and the preview lists it under `to_create` rather than `unmatched`. Older backups have no `source`
and import as before.

### BoardGameGeek (games and plays)

Imports a BGG user's **owned games** and **logged plays** into Games (not the media library).
It needs the server's BGG token (`providers.bgg.token`, see
[providers/bgg.md](providers/bgg.md#authentication-token-required)); the wizard says so and links
to those docs when it is missing, and the API answers **503** with the same message. It has its
own endpoints because the data is games, players and plays rather than media entries; progress and
the final report use the same job machinery (`/api/import/jobs/{id}`, one import per user at a
time, jobs private to the user who started them). The generic `/api/import/preview` rejects
`source=bgg`.

> **Unverified against the live service.** The development sandbox cannot reach
> `boardgamegeek.com`. Everything here is tested against **hand-written XML fixtures**
> (`backend/tests/fixtures/bgg/`) only; check an import with a small account first.

Request body (preview and commit):

```json
{"username": "jeroenlam", "me_names": [], "import_collection": true, "import_plays": true,
 "fetch_details": false, "on_conflict": "skip"}
```

* `me_names`: BGG player names or usernames (case-insensitive) that mean *you*. Empty means the
  BGG username. A play line whose name **or** username is in the list becomes your "me" player
  (see [games.md](games.md#the-me-player)); every other line becomes a player by name.
* `import_collection` / `import_plays`: at least one must be on.
* `fetch_details`: also fetch image, year, player counts and so on for each **new** game
  through the BGG client (one request per game at 1 per second, at most 300 per import; the
  rest keep the data from the collection/play and can be refreshed later with
  `/api/games/{id}/refresh-bgg`). Off by default.
* `on_conflict`: `skip` (default), `merge` (fill what is missing) or `overwrite`, for games and
  plays that already exist (below).

Data read: `/xmlapi2/collection?username=&own=1&subtype=boardgame&stats=1` and
`/xmlapi2/plays?username=&page=N` (100 plays per page). BGG may answer **202 "queued"** for a
collection: the client retries with backoff (2, 4, 8, 16 s, five attempts) and then fails with
"try again later" (**502**; in a job the error appears as the job's error). An unknown user is
**404**, a missing or rejected token **503**, BGG rate limiting **429**, other failures **502**.
Responses of these calls are never cached. The preview and the commit each read BGG
(the commit reads inside its job), so a long play history means a wait in the preview: the client
sends at most one request per second.

| BGG | LumTracker |
| --- | --- |
| collection item `objectid`, name, year, image/thumbnail, min/max players, playing time | `game.bgg_id`, `name`, `year`, `image_url`, `min_players`, `max_players`, `playing_time_minutes`; `source = bgg` |
| play game (`objectid`, `name`) | the game by `bgg_id` (created if missing, also when it is not in the collection) |
| play `date` | `played_at` at 12:00 UTC of that day (the calendar day stays the same in every timezone); a play without a valid date is *failed* (`no valid date`) |
| `length` (minutes, `0` = unknown) | `duration_minutes` |
| `location` | `location` |
| `comments` | `notes` |
| `quantity` > 1 | **one** play; the notes get "Logged on BoardGameGeek with quantity N; imported as one play." |
| `incomplete` | no winner is recorded; the notes say so |
| `nowinstats` | no winner is recorded |
| player `name` (else `username`) | player by name, case-insensitive (existing players are reused, archived ones too; new ones are created); a name or username in `me_names` is your "me" player |
| player `score` | `score` when numeric. Text such as `A+` is not kept. A score of `0` or empty is "no score" unless another player of that play has a non-zero score |
| player `win` | `is_winner` |
| `startposition`, `color`, `new`, `rating`, `userid` | not imported |

Winners follow [games.md](games.md#who-won): when any player has the win flag, exactly those
players win (everyone else is recorded as not winning). When no player has it (and the play is
neither `nowinstats` nor `incomplete`) the usual rule applies, so the highest numeric score wins;
for games where the lowest score wins, BGG users usually tick the win flag, otherwise fix the play
afterwards. A play logged without players gets you as its only player. A player line without a
name or username is skipped, and the same name twice in one play is merged into one (both with
a warning). BGG plays carry **names, not accounts**: two different people called "Alex" become
one player and one person under two spellings becomes two. Use the *me* names and
[merge players](games.md#players) to fix that. Plays that are not board games (video games,
RPG items) are skipped with a warning. Co-operative plays are not detected (BGG does not record
it); all plays are imported as competitive.

**Idempotent re-import.** No BGG id is stored on plays (no schema change). A play is
recognised by `(game, day, set of players, location ignoring case)`. If the same key occurs N times
in BGG and M times already in LumTracker, only N - M plays are created, so identical sessions
logged twice on one day are kept, and importing the same history again changes nothing. If you
edit a play's location or players in LumTracker, the next import sees it as new (the preview
shows how many plays already exist).

| `on_conflict` | Existing game | Existing play |
| --- | --- | --- |
| `skip` | untouched | untouched |
| `merge` | blank fields (year, image, player counts, playing time, ...) are filled | blank duration, notes and location are filled and missing scores are added; nothing else changes |
| `overwrite` | name, year, image, player counts and playing time are replaced by the imported values that BGG provides | duration, notes, location and the results (scores, winners) are replaced |

**Preview** returns `{username, collection_items, plays_found, truncated, games_to_create,
games_existing, players_to_create, players_existing, me_matches, unknown_me_names,
plays_to_create, plays_existing, rejected, warnings}`. `players_to_create` is the list of new
players (names BGG has that you do not), `me_matches` the names that mapped to you and
`unknown_me_names` the entries of `me_names` that appear in no play (usually a typo). The
wizard lets you edit the names and refresh the preview before starting.

**Limits** (`portability/limits.py`): at most 50 `/plays` pages (5 000 plays), 5 000 collection
items and 300 detail fetches per import. Beyond that the import keeps what it read, sets
`truncated` and adds a warning. BGG lists plays in the order it chooses; for a history longer
than the limit, import in several runs is not possible yet (the client supports
`mindate`/`maxdate`, the API does not expose them). Each game and play is its own savepoint:
a failing one is reported (`failed`) and the rest continues. The job counters count
games, plays and rejected plays together.

### Limits

| Limit | Value |
| --- | --- |
| Upload size (compressed size for `.gz`) | 20 MB (`413`; a `Content-Length` is required, `411`) |
| Decompressed size (`.gz`) | 100 MB (`413`) |
| Entries per import | 20 000 (`413`) |
| JSON request body | 64 KB |
| Book lookups per import (books without a local match) | 1 000 |

All three file formats accept gzip (`.xml.gz`, `.json.gz`). The limits live in
`portability/limits.py`.

## Matching

Entries are matched by external id only, scoped per media type: `ExternalId` is unique on
`(provider, media_type, external_id)` and the official MAL provider's and Jikan's ids share the
`mal` namespace (so a MAL id matches whatever was stored through either, or through AniList's
`idMal`). When an item's
ids point at different local media the first id wins and a warning is added.

Items not in the database are fetched through `AggregationService.materialize`: MAL ids via
the official `mal` provider when it is configured (a Client ID is set, see
[providers/mal.md](providers/mal.md)) and via Jikan only when it is not, AniList ids via AniList, other namespaces via the provider of the same name; the first
enabled provider that serves the media type is used. If none can, the entry is *unmatched*
with that reason. Entries without a usable id are *unmatched* too.

## Preview report

`POST /api/import/preview` returns `{source, total, matched, to_fetch, unmatched, conflicts,
unchanged, warnings}`. `matched` is everything found locally, `to_fetch` what commit will
download, `conflicts` the matched entries already in the library whose values differ (each
lists `field`, `current`, `incoming`), `unchanged` those that are identical. The preview never
writes and never calls a metadata provider (except reading an AniList user list).

## Commit

Options: `on_conflict` (default `skip`) and `skip_unmatched` (default `true`; when `false`
the commit is refused with `409` if any entry cannot be matched).

| `on_conflict` | Entry already in the library |
| --- | --- |
| `skip` | untouched |
| `overwrite` | incoming values replace the entry (and its per-unit records) |
| `merge-newer-progress` | if the incoming data is further along (progress, then repeat count, then status) it replaces the entry, otherwise only blanks are filled; repeat count and volume progress never go down |

Sources other than a backup never erase data they do not carry (no score in MAL does not
clear your score). Imported counters are clamped to the known unit/volume counts, a
*completed* entry without a counter gets the full count, and an inconsistent completion date
is dropped, each with a warning. For MAL/AniList, units up to the progress counter are also
marked consumed (`source=import`) so later unit tracking stays consistent.

Every entry is its own transaction, processed with bounded concurrency (4). A failing entry
never aborts the import: it ends as `created`, `updated`, `skipped`, `unmatched` (not found at
the provider, no provider) or `failed` (provider error/timeout, unexpected error). Transient
database conflicts are retried. Entries for the same work in one file are serialised so the
media is fetched once.

## Jobs

`POST /api/import/commit` returns `202` with a job:

```json
{"id": "...", "state": "pending|running|done|failed",
 "counters": {"total": 120, "processed": 40, "imported": 35, "skipped": 3, "unmatched": 1, "failed": 1},
 "report": null, "error": null, "created_at": "...", "started_at": "...", "finished_at": null}
```

`processed = imported + skipped + unmatched + failed`. When done, `report` holds the counts
(`created`, `updated`, `skipped`, `unmatched`, `failed`), `problems` (every entry that was not
imported, with outcome and reason) and `warnings`. For an AniList username the list is
fetched inside the job, so errors such as an unknown user end the job as `failed`.

Jobs are asyncio tasks owned by the app (`app.state.imports`), kept in memory, forgotten one
hour after they finish, and owned by the user who started them (`404` for anyone else). A user
can have one active import at a time (`409` otherwise). On shutdown running jobs are cancelled
and awaited; an import interrupted by a restart is simply started again (already imported
entries are skipped or updated according to the policy).
