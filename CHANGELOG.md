# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Edit details for any book (issue #122, see `docs/books.md`, section Editing metadata). The book's media page
  has an *Edit details* form for every field of `PATCH /api/media/{id}/book`: prefilled, saving only the changed
  fields, author rows that work on a phone, and the ISBN, cover and reset messages shown next to their fields. A
  provider book's pinned fields show an *edited* mark with *Reset to provider data*; a book added by hand has
  neither, and the form says why.
- Wrapped, a yearly summary of what you consumed (issue #119, see `docs/wrapped.md`). LumTracker
  records, per UTC month, how much you consumed in each category: anime episodes, series episodes,
  movies, manga chapters, book pages and game plays. A counter rise, a newly marked unit or a new
  game play adds to the current month (a play to the month it was played); decreases, edits and
  imports record nothing. New endpoint `GET /api/wrapped?year=YYYY` returns the totals, the twelve
  monthly counts and the busiest month per category, and the years with activity. Migration `0025`
  adds the `activity_month` table and backfills it from dated unit progress and game plays (counter
  progress without dates is not backfilled). OpenAPI regenerated.
- Editing the metadata of any book, manual or provider-sourced (issue #121, see `docs/books.md`,
  section Editing metadata). `PATCH /api/media/{id}/book` changes the title, subtitle, publisher,
  language, edition, description, authors, year, page count, ISBNs and cover; a field the edit
  changes is pinned, so the provider refresh keeps it. `reset` hands fields back to the providers.
  The book detail returns `pinned_fields`. Migration `0026` adds `media.pinned_fields`.
- Wrapped page at `/wrapped` (issue #120, see `docs/wrapped.md`, section In the app): a year
  select limited to the years with activity (the year is in the URL), the year total and a monthly
  column chart per category, the busiest month of each category, and totals across categories.
  Linked from the Home page and the main navigation.

## [0.4.2] - 2026-12-30

### Added

- Finishing comparisons: for each other player, how often they finished above or below the player
  (and level), over the plays they shared. On My stats ("Finishing against you") and the player stats
  page ("Finishing against <player>"). New endpoint `GET /api/games/players/{player_id}/comparisons`
  (see `docs/games-stats.md`, "Finishing comparisons").
- Player group tags in the app (issue #118, see `docs/games.md`, sections Players and Play form). The players page has a group picker per player (None or an active group, shown with its colour swatch and name), sent as `group_id` on PATCH; the add-player form takes an optional group. The play form prefills the group that all its players share, with the note "Group inferred from the players: <name>. Change or clear it.", and always sends `group_id` (the shown value, or `null` when cleared). Frontend only; no endpoint changed.
- Player group tags and inference (issue #117, see `docs/games.md`, section Player tags and inference). A player can carry one play group (`group_id` on `POST /api/games/players` and on `PATCH /api/games/players/{id}`, `null` clears). `PlayerOut` returns `group_id` and `group_name`. A new play with no `group_id` takes the group that all its players share, else none; an explicit `null` means no group. Migration `0024` adds `player.group_id`. OpenAPI regenerated.
- Overall statistics page (issue #115, see `docs/games-stats.md`, section All players). The new **Overall** tab (`/games/stats/overall`) shows every player with their plays, wins, losses, draws, win rate, average finishing position out of 8 (two decimals, a dash when there is no order) and favourite game. The filters stay in the URL when switching tabs, and the column headers sort the table. Frontend only; no endpoint changed.
- All-players statistics (issue #113, see `docs/games-stats.md`, section All players). `GET /api/games/stats/overall` takes the same filters as `GET /api/games/stats` (except `player_id`) and returns `players` (one row per player with a play in the filter: `plays`, `wins`, `losses`, `draws`, `win_rate`, `average_position_8` on an 8-player scale, and `favourite_game`) plus `filters` and `has_me`. OpenAPI regenerated.

### Changed

- Score-only plays derive their ranks (issue #116, see `docs/games.md`, section Who won). When every result of a competitive play has a score and no rank or explicit winner, the rank is derived from the scores (higher is better, ties share a rank by competition ranking: 1, 1, 3) and stored like a ranked play. Winners are unchanged. Results of such plays now list by rank, and they count toward the average rank. Existing plays are not migrated.
- The Games statistics are split into separate pages with a tab bar on each (issue #114, see `docs/games-stats.md`, section Pages): **My stats** (`/games/stats`: totals, record, head to head, groups, activity), **Game stats** (`/games/stats/games`: by game, who beats whom, ratings) and **Player stats** (`/games/stats/players`: every player's figures, each name opens that player's page). The filters stay in the URL when switching tabs. `/games/results` redirects to `/games/stats`; the old `/games/stats?player=` link still redirects to the player page.
- Play lists sort each play's players best first: by rank, then by score, then by name (see `docs/games.md`, Plays). Only the display changes; the stored order is unchanged.

## [0.4.1] - 2026-12-26

### Added

- Season names (issue #111, see `docs/manual-series.md`, section Season names). A season can carry an optional name, such as an arc of a fan edit. Migration `0023` adds `media_season`. `POST /api/media/manual/series` and `PATCH /api/media/{id}/manual-series` accept `name` per season (a blank or `null` name clears it on a PATCH). `PUT /api/media/{id}/season-names` names the seasons of any anime or series, provider or manual, and never changes episodes. The media detail returns `season_names`, and the library's per-season rows return `season_name` (the resolved name, or `null`). The source's name wins over the user's when one is ever stored.
- Season names in the app (issue #112, see `docs/manual-series.md`, section In the app). The add form and the episodes panel take a season line of `number name: episodes` (the name is optional, and `1: 8` still works), and the episodes panel edits each season's name beside its count and takes a name for a new season. Every anime and series page has a *Season names* editor that calls `PUT /api/media/{id}/season-names` with the changed names only. Season labels show `N Name` when a season has a name, else `Season N`, on the media page and in the library.

## [0.4.0] - 2026-12-27

### Added

- Win-loss results page for the Games module at `/games/results` (linked from the game stats page). It has the same filters as the game stats page and shows only the wins, losses, draws and win rates: an overview, a table by game and a table against each player. See `docs/ui-stats.md`, section Win-loss results.
- Series and anime added by hand, the same way books are (issue #107, see `docs/manual-series.md`). `POST /api/media/manual/series` creates a manual anime or series (`source = manual`, never refreshed from providers) with an optional announced total, release status, year, description, cover and seasons (each season's episodes out, stored as released episode rows). A manual series with the same title and type (case-insensitive) is a `409` with the existing `media_id`; a failed cover is a warning. `PATCH /api/media/{id}/manual-series` sets the announced total (`null` for unknown), the release status or the episodes out per season, adds episodes but never removes them (`422`), and returns the media detail. The library counts the episodes out through the existing released rules. OpenAPI regenerated.
- Series and anime added by hand in the app (issue #108, see `docs/manual-series.md`, section In the app). On Watch search results (anime, series and all-types searches) a *Can't find it?* action opens a form prefilled with the search text: type, title, year, status, announced total, seasons (one `number: episodes` line each) and description and cover. A duplicate offers the existing entry. On a hand-made anime or series page an *Episodes* panel sets the announced total, the status and each season's episodes out, or adds a season; it sends only the changed values and shows the server's message when a count would go down. Frontend only; no endpoint changed.

### Changed

- The Docker image is built on Python 3.15 (`python:3.15-slim`, Dependabot #99). The backend still runs and is tested on Python 3.13 in CI.
- Dependency updates: eslint 10.17.0, typescript-eslint 8.76.0, vite 8.4.5, `@types/react` 19.3.4, and the backend group (fastapi 0.168.4, apscheduler 3.11.4, mypy 2.5.0 and others). The mypy 2.5 errors that came with the update are fixed in the tests and in `home/service.py`, with no behaviour change.

### Fixed

- Search matches an AniList title and a MAL title for the same work as one result, through the shared MAL id and alternate titles.

## [0.3.1] - 2026-12-17

### Added

- Who-beats-whom matrix on the game stats page (issue #97, part of #67, see `docs/games-stats.md`, section Rivalries, and `docs/ui-stats.md`, section Who beats whom). `GET /api/games/rivalries` (filters `year`, `game_id`, `group_id`, `kind`) gives, for every pair of players in the filtered competitive plays, the plays one placed above the other, the ties and the undecided plays (placement order: rank, else score; cooperative and solo plays are left out), with the players, every ordered pair as a cell and the ten most-played pairs with the closest record first. The page shows an accessible table (rows beat columns, wins-losses in each cell, a colour scale that is also written as text, the full reading on hover and for screen readers), pairs with fewer than 5 decided plays are marked *few plays*, and a *Closest rivalries* list gives the same figures as text. The application user is included as a player, flagged "(you)". Existing statistics do not change. OpenAPI regenerated.
- Placement statistics on the player stats page (issue #95, part of #67, see `docs/ui-stats.md`, section Player placement, and `docs/games-stats.md`). The page at `/games/players/:id/stats` has a *Where they place* section from `GET /api/games/players/{id}/placements`: the plays with a placement (and the skipped ones by reason), the average normalised placement with a 0 (first) to 1 (last) scale, a 10-bin histogram of normalised placement, a view per player count (2, 3, 4, 5 and 6+, each with its average, win rate and a small histogram) and a sortable per-game table that sets the game filter. An average on fewer than 3 used plays is marked *few plays*. A player with no play that has an order sees why. Frontend only; no endpoint changed.
- Low-sample win rates are marked on the games stats pages (issue #98, see `docs/games-stats.md#sample-size` and `docs/ui-stats.md`). A win rate on fewer than 5 decided plays (one constant, `LOW_SAMPLE_MIN_DECIDED`, in `frontend/src/features/games/sampleSize.ts`) is shown muted with the text *few plays* and a tooltip saying the rate is not reliable yet. It applies to the overview record, the head-to-head table, the per-game and groups tables and the player stats page. The figures and the sorting do not change, and no row is hidden. The marker is computed in the frontend from counts the API already returns; no endpoint changed. Per-game rows of other players on the player page are not marked yet, because the API does not return their decided plays per game.
- Skill ratings (Elo, issue #96, part of #67, see `docs/games-stats.md`, section Rating, and `docs/ui-stats.md`). `GET /api/games/ratings` rates every player from the competitive plays with a placement (rank, else score; ties share a position), replayed in `played_at`, then id order: starting rating 1500, K factor 32, each pair scored 1 / 0.5 / 0 and averaged over the opponents. Cooperative, solo and no-order plays are skipped. It takes `year`, `game_id`, `group_id`, `kind` (each period starts from 1500) and `player_id` (output only), and returns the players with rating, change over the period, rated plays and a history (capped at 200 points, downsampled), plus a rating table per game. The game stats page has a *Ratings* section, the player stats page a *Rating* section with a line chart. A rating on fewer than 5 rated plays is marked *few plays*. Existing statistics are unchanged.

### Changed

- Games statistics are split into two pages (issue #93, see `docs/games.md` and `docs/ui-stats.md`). The game stats page at `/games/stats` keeps the overview, the per-game table, the groups summary, activity and the head-to-head table; each opponent there links to their player stats page, with the period, group, kind and game filters carried over. The new player stats page at `/games/players/:id/stats` shows one player's record across their plays (the filters stay in the URL), their per-game table and their head-to-head versus you, all from the existing `GET /api/games/stats?player_id=`; no endpoint was added. The player page is linked from the Players page (*Stats*), the head-to-head table and the player names in the play lists. The old *Players* table on the game stats page moved out (use the player links). An old `/games/stats?player=ID` link redirects to that player's page.
### Added

- Placement statistics for a player (issue #94, part of #67, see `docs/games-stats.md`, section Placement). `GET /api/games/players/{player_id}/placements` places the player in each play, by rank (else by score), with tied positions sharing the average, and normalises it to (p - 1) / (n - 1), so 0 is first and 1 is last. It returns the used and skipped plays (no order, cooperative, solo), a 10-bin histogram of normalised placement, averages, the win rate, a breakdown by player count (2, 3, 4, 5 and 6+) with a 5-bin histogram each, and a breakdown by game. It takes the filters `year`, `game_id`, `group_id` and `kind`. No migration; existing statistics definitions are unchanged.

## [0.3.0] - 2026-12-16

LumTracker is now three modules in one app: **Watch** (anime, movies and series), **Read** (manga and books)
and **Games** (board games, which are not media). Each module has its own navigation, home, library, search and stats,
and a user can hide the modules they do not use. Books come from Open Library and Google Books, can be added by hand,
and can be imported from Goodreads and StoryGraph. Board games come from BoardGameGeek or by hand, with plays, players,
winners and statistics. Games also have play groups, game kinds (board, computer, web, other) and a Steam store source. The backup format is version 5 and carries games.

### Added

- Play groups for board games (issue #90, see `docs/games.md` and `docs/games-stats.md`). A user can keep several named groups (for example two friend groups) and each play belongs to one group or none, so win rates are counted per group. Players stay shared, so a person can play in several groups and has separate head-to-head records in each. `GET / POST /api/games/groups` and `PATCH / DELETE /api/games/groups/{id}` manage them (archived groups are hidden by default, and deleting a group keeps its plays, which become untagged). Plays take `group_id` on create and patch (`null` untags), and the play list filters by `group_id`. `GET /api/games/stats` takes `group_id` to scope every figure to one group (404 for a foreign group) and returns a `groups[]` summary with each group's plays, wins, losses and win rate. Without `group_id` the figures are unchanged. The Players page has a *Groups* section, the play form a *Group* select, each play shows its group, and the stats page a *Group* filter with a groups table on the all-groups view. Migration `0020` adds the `play_group` table and a nullable `play.group_id`. The backup is version 3: its games section carries the groups and each play's `group_key`, and version 2 backups still restore (with no groups).
- Game kinds for the Games module (issue #91, see `docs/games.md#kinds` and `docs/games-stats.md`). Every game is a board game (`board`, the default), a computer or console game (`video`), a web game such as GeoGuessr (`web`) or `other`. The manual add and edit forms take any kind; BoardGameGeek adds stay board games. Editing a game's kind does not touch its plays. Score-only plays (scores, no winner) and undecided plays (no scores, no winner) are valid for every kind, and single-participant plays count as played. `GET /api/games` takes `kind`, and `GET /api/games/stats` takes `kind` (422 for an unknown kind); it composes with the other filters and is echoed in `filters`. The games list and the stats page have a kind filter (`?kind=`), cards and the game page show a kind badge, and the play form's game select shows each game's kind. Migration `0021` adds `game.kind` (existing games become `board`). The backup is version 4: its games carry `kind`, version 3 files restore new games as board games, and version 2 files still restore.
- Steam store for computer games in the Games module (issue #92, see `docs/providers/steam.md` and `docs/games.md`). The new key-free source `steam` searches the public Steam store and adds a game with its header image, release year, developers, store categories and store link, as a computer game (kind `video`, which can be changed afterwards). `GET /api/games/search-steam?q=` lists store apps (flagging the ones the user already has), `POST /api/games/from-steam` adds one by app id (409 with `details.game_id` for a duplicate, 422 for a DLC or other non-game) and `POST /api/games/{id}/refresh-steam` refreshes it from the store. Steam appears under *Settings > Sources* in a *Games* group (enabled by default, with a *Test*) and is never asked for media searches. The add-game screen has a *Search Steam* tab; a game page links to the store and credits Steam. Migration `0022` adds a nullable, per-user unique `game.steam_app_id`. The backup is version 5 and carries the Steam id (version 4 files still restore). The store's endpoints are undocumented and were not reached from the development sandbox: the responses are hand-written fixtures and the terms and rate limit are unverified.
- Module homes, a hub and global search (issue #85). Read has its own home at `/read/home` (reading now with page progress and a +1 page, *Want to read*, recently finished); Watch keeps its home at `/watch/home`, and Games' home at `/games/home` has the same layout. The module switcher opens each module's home, and `/home` goes to the last module's home (Watch's when none was used). A hub at `/hub` has a card per enabled module with its counts and what is in progress or the last play. Settings > General > *Start page* chooses *Last module* (the default) or *Hub* for `/`, kept in the browser and offered with more than one module visible. A search box in the header (desktop) and top bar (mobile) searches every enabled module at once, grouped by module: library titles and provider results for Watch and Read, the games and players for Games. `/` focuses it, Enter opens the first hit, arrow keys move through the results and Escape closes. See `docs/modules.md` (module homes, hub and global search).
- Books no provider knows can be added by hand (issue #88, see `docs/books.md`, Manual books). `POST /api/media/manual` creates a book (title required; authors, subtitle, publisher, year, language, edition, page count, description, cover URL and optional ISBN-10 / ISBN-13 with check-digit validation). The book is `source = manual` (new `media.source` column, migration `0019`) and is never refreshed from providers (refresh answers `409`; bulk refresh and the scheduler skip it). A duplicate ISBN answers `409` with the existing book's id and nothing is created. A cover that cannot be saved is a warning. Add it to a library with `POST /api/library`; a provider match can be linked later with the mismatch fixer. The Read search page offers *Can't find it?* on book searches, opening a manual book form (a full-screen sheet on phones) prefilled with the search text; the new book opens with a confirmation. Native backups carry manual books' facts: a restore reuses a manual book with the same title, authors and page count (or one matching an ISBN) and recreates the others; the import preview lists those under `to_create`.
- Read module UI for books (`/read/*`, issue #75): the library shows books and manga with a type chip each, book cards show authors and the year and publisher line, and progress reads "Page 212 of 480". The book page (`/read/media/:id`, old `/media/:id` links redirect) has the cover, title and subtitle, authors, publisher, year, language, edition, pages and copyable ISBN-10 / ISBN-13, then description, genres, alternative titles, credits, sources with attribution, your library and groups; a page counter with a number input, +1, +10 and *Mark finished*; the mobile accordions. Continue cards show a book's page, and search results show a book's authors. `MediaSummary` gained `authors` and `publisher`, and search results gained `authors`. See `docs/books.md` (UI).
- Book figures on the Read stats page (`/read/stats`): the All tab shows *Books finished* and *Pages read* tiles, and the Books tab shows books finished per month or year, pages read per period, a rating distribution with the mean rating, the longest, shortest and average page count, top authors and genres of the finished books, the books in progress with the pages left, and a book recap with the year. `GET /api/stats` gained `totals.books_finished` and a `books` block (plus `recap.books`), scoped by `type`, `module` and `year` like the rest; books have no minutes. See `docs/stats.md` and `docs/ui-stats.md`.
- Import Goodreads and StoryGraph library exports (CSV) into the Read module: two new sources in the import wizard with help on where to get the file, `POST /api/import/preview` and `/commit` with `source=goodreads` or `storygraph` (the header is checked against the declared source; the other format and unknown files are refused with a clear message). Shelves and read statuses become library statuses, ratings are scaled to 0-100, read and start dates, review and notes, and the read count becomes the repeat count. Each book is matched by ISBN-13 and then ISBN-10 at Open Library and Google Books, then by title and author (the provider's credits must agree), through the normal dry run, conflict policies and progress job. Quoted multi-line reviews, the Excel `="978..."` ISBN form, UTF-8 byte-order marks and duplicate rows are handled. See `docs/import-export.md`.
- Books aggregation tests (`tests/test_books_aggregation.py`): merge of two providers, ISBN dedupe in either order, different volumes separate, missing page counts, priority overrides, adding twice, forced refresh and the cover placeholder, plus an end-to-end ISBN search, add and refresh through the API with hand-written provider responses.
- Search hits from Open Library and Google Books carry the authors and ISBNs of the work (`SearchResult.authors` and `SearchResult.isbns`), which the book matching uses.
- Games statistics page at `/games/stats` (Stats in the Games navigation): overview cards, a sortable head-to-head table with every player's win rate against you (record, rate bars, streaks, cooperative record apart, per-game breakdown on expand), per game and per player tables, plays per month or year, and year, game and opponent filters kept in the URL; stacked cards on mobile. `GET /api/games/stats` head-to-head rows gained `games[]`, the per-game split. See `docs/games.md`.
- Games screens under `/games`: home with recent plays and winners, a games list (search, sort, archived, pagination) with Add game via BoardGameGeek search (with the required credit and a manual fallback when BGG is unavailable) or by hand, a game page with play history, a players page (add, rename, colour, archive, merge, delete; "me" protected) and a play form for competitive (winner marks, scores, ranks) and cooperative plays, with edit and delete. See `docs/games.md`.
- The JSON backup (`GET /api/export`, `POST /api/import/backup` and the import job) now carries Games data: games (BGG id, archived flag, image, year, players, time, notes), players (colour, archived, the "me" player) and plays with their results (winner, score, rank, team, cooperative outcome), under a new `games` section with local keys. Backup `version` is now 2; version 1 backups still import. Restoring matches games by BGG id or name, players by name (the "me" player maps to your own), and plays by game, time and players, so restoring twice never duplicates; the dry run reports games, players and plays to create or already present. See `docs/import-export.md`.
- Games statistics API `GET /api/games/stats` (filters `year`, `game_id`, `player_id`, `include_archived`): totals and win rate of the application user, head to head against every other player (my wins, their wins, draws, win rates, current and best streaks, cooperative plays kept separate), per game and per player figures, plays per month or year, most played games and frequent opponents. See `docs/games-stats.md`.
- Import a BoardGameGeek user's owned games and logged plays into Games: new source *BoardGameGeek* in the import wizard (username, which parts to import, optional detail fetch, "my names" mapping to the me player, skip/merge/overwrite) and `POST /api/import/bgg/preview`, `/commit` and `GET /api/import/bgg/status` with the usual job progress. Games are created by `bgg_id`, players by name (case-insensitive), plays with scores, winners from the win flag, duration, location and notes (quantity above 1 is noted, not duplicated); re-importing is idempotent. `BggClient` gained `collection(username)` (with 202 "queued" retries) and `plays(username, page, ...)`. Needs the BGG token; capped at 50 pages / 5 000 plays. Tested with hand-written XML only, not against the live service. See `docs/import-export.md`.
- Open Library provider `openlibrary` for books (no key, enabled by default, switchable per user under *Settings > Sources*): search by title or by ISBN (10 or 13 digits, hyphens allowed), works with the page count (`unit_count`), ISBN-10/13 (as external ids), publisher, language, edition and first publish date taken from the best edition (language preferred, then pages, ISBN, publisher; deterministic), authors, translators and illustrators, subjects as genres, covers and the series name (in the description; no relations, Open Library has no addressable series). One request per second, 24 hour cache, generic User-Agent. The response shapes are hand-written, not recorded from the live API. See `docs/providers/openlibrary.md`.
- Google Books source for books (`googlebooks`, Read module): search by title, author (`inauthor:`) or ISBN and volume details with subtitle, publisher, language, description (HTML turned into text), authors, ISBN-10/13 (stored as `isbn10` / `isbn13` external ids), page count, categories as genres, cover and published date (partial dates accepted). Works without a key at a low quota; an optional `LUMTRACKER_PROVIDERS__GOOGLEBOOKS__API_KEY` raises it (never logged; 429 and quota errors say so). Provider details gained `subtitle`, `publisher`, `language` and `edition`, which the aggregation now stores on the media. See `docs/providers/googlebooks.md`.
- REST API for the Games module under `/api/games`: list, search, add (by hand or from BoardGameGeek), edit, archive and delete games with play counts and last played date; manage players (rename, colour, archive, merge); log, list, edit and delete plays with per-player results and winners. Everything is per user. See `docs/games.md`.
- BoardGameGeek source for adding games: `lumtracker.games.bgg` with `BggClient.search` / `get` (XML API 2, base games and optionally expansions; name, year, images, players, playing time, weight, designers, categories, description), `get_bgg_client(settings)`, and `LUMTRACKER_PROVIDERS__BGG__TOKEN` (bearer token; a missing or rejected token is a clear config error and manual game creation keeps working). The shared HTTP client gained `get_text` (XML bodies, 202 "queued" retries) and `auth_statuses`. See `docs/providers/bgg.md`.
- Books as a media type (`book`, page-based): progress is a page counter on the library entry (`progress` = current page, `unit_count` = page count, no per-page rows), a book is always fully released, and completing it (or reaching the last page) sets it to completed. New `media` columns `subtitle`, `publisher`, `language` and `edition` (migration `0018_books`), `translator` and `illustrator` credit roles, ISBNs as `isbn10` / `isbn13` external ids and `GET /api/stats` totals `pages_read`. Books belong to the Read module (UI, Open Library and Google Books; see the entries below). See `docs/books.md`.
- Games data model: per-user `game`, `player`, `play` and `play_result` tables (migration `0017_games`), a lazily created non-deletable "me" player, and play rules in `lumtracker.games.service` (a result per player, ties allowed, shared outcome for cooperative plays, winners derived from explicit winner, then rank, then score). See `docs/games.md`.
- Module switcher in the desktop sidebar and the mobile More sheet (it opens the same screen in the other module); the last used module is remembered per browser.
- Settings > General > Modules: hide the modules you do not use. A hidden module leaves the switcher and its URLs open the first module that is left.
- The debug panel shows the active and enabled modules.
- Modules groundwork: a registry of the Watch, Read and Games sub-applications on the backend (`lumtracker.modules`) and frontend (`src/modules`, `useModules()`), `GET /api/modules` (id, label, media types, enabled for you) and a `hidden_modules` preference on `/api/me/preferences` to hide modules per user. See `docs/modules.md` and the Modules section of `docs/architecture.md`.
- Module-scoped APIs: `GET /api/library` (and `/library/franchises`, `/groups/library`), `/api/library/stats`, `/api/home`, `/api/search`, `/api/discover`, `/api/calendar`, `/api/feed/new` and `/api/stats` take an optional `module` (`watch`, `read`, `games`) that narrows them to the module's media types (status and type counts, stats `categories` and the `media_types` counts included). An unknown module is a 422; a `type` outside the module, or `games` (which owns no media types), gives an empty result. Without `module` nothing changes. See the Module-scoped APIs section of `docs/modules.md`.

### Changed

- Books are merged across Open Library and Google Books into one `Media` per work (see `docs/books.md`, Aggregation). Search collapses the hits of both sources for the same book (shared ISBN, or the same authors and title; different volumes such as *Dune* and *Dune Messiah* stay apart), and an ISBN query resolves to one result. Fields follow a documented priority: Open Library for ids, authors, genres, first publish date and cover; Google Books for description, page count, publisher, language and subtitle. `aggregation.field_priority` overrides it, with a new `edition` group. ISBNs come from the edition that gave the page count. Adding a book from either source, in either order, yields the same `Media`.
- Book covers: Open Library's cover is preferred and Google Books' is the fallback; Open Library's 1x1 placeholder GIF is never cached. Forced refresh (`POST /api/media/{id}/refresh`, and the bulk *Books* scope in Settings) works for books and bypasses the caches; books keep the 30-day finished refresh interval.
- The app is now split into three sections with their own URLs: Watch (`/watch/*`: anime, movies, series), Read (`/read/*`: manga and books) and Games (`/games/*`: board games). Watch and Read each have their own navigation, home, library, search, discover, calendar, stats and groups; Games has its own home, library, players, stats and plays. Each only offers its own media types, and every request sends the module, so lists, counts, caches and prefetching are per module. The old URLs (`/library`, `/search`, `/groups/3`, ...) redirect to the last used module with query string and hash kept, and `/media/:id` to the module that owns the media's type. Settings, import / export, automation, integrations, login and setup stay global. See `docs/modules.md`.
- Settings has a Sources tab (`/settings/sources`) between General and Automation. The provider on/off switches and the Test buttons moved there from General, grouped under Anime, Movies, Series, Manga and Books; a source that serves several types appears under each, with one switch. The "Refresh source data" card moved there too. General keeps Display, Modules and Streaming. The old `#sources` anchor on General redirects to the new tab, and `/settings/general` still works.
- The library cookie (`lumtracker_library`) is now kept per module: Watch keeps the existing top-level fields (an old cookie keeps working), Read has its own sort, view, grouping, page size and hide-completed choices.

## [0.2.0] - 2026-12-15

### Added

- Stats per category: `GET /api/stats` takes an optional `type` (media type) that scopes every figure to it and returns a per-type `categories` summary (entries, units, minutes, mean score). The stats page has a media type chip strip (`?type=`, combined with the period): *All* shows a *By category* table, a type tab shows its charts and hides irrelevant figures (no minutes for manga, no chapters for anime). Watch time is now shown as days, hours and minutes (`3d 4h 12m`). See `docs/stats.md` and `docs/ui-stats.md`.

### Changed

- Library: the status tabs and the media type chips now count against each other, so the numbers always match the list. Selecting a media type narrows the status counts (and the status "All"), and selecting a status narrows the type counts: with *Paused* selected the type chips show how many paused entries each type has, and "All" is their sum. `GET /api/library/stats` takes optional `type` and `status` filters for this (the filter never narrows its own facet, so every tab and chip stays visible).
- Release 0.2.0.

## [0.1.0] - 2026-12-11

### Added

- Movie franchises: the TMDB provider reads a movie's collection (`belongs_to_collection`, `GET /collection/{id}`) and relates consecutive parts, ordered by release date with undated parts last, as `sequel`/`prequel`, so movie sequels such as the Matrix or Captain America films group into a franchise. Existing movies get the relations on their next metadata refresh or a forced refresh; no migration. Series are unchanged. See `docs/providers/tmdb.md` and `docs/franchise.md`.
- Home: the *Continue* section is split per media type (Anime, Movies, Series, Manga; empty types hidden, with counts) and the `limit` of `GET /api/home` now applies per type, so a manga backlog cannot starve anime. *Coming up this week* lists releases of every entry except dropped ones (before: current only). Library cards are tinted by status: completed slightly green, paused slightly orange, dropped slightly red, planning slightly lighter, current unchanged (light and dark mode, grid, list and mobile). See `docs/home.md` and `docs/ui-library.md`.
- Library: a *Per page* choice (24, 48, 100 or 200) in the toolbar and the mobile *Filter and sort* sheet, saved in the `lumtracker_library` cookie as `pageSize` (unknown values fall back to 24; `?limit=` overrides it for one view). It applies to the plain, franchise and my-groups listings, resets to page 1 when changed, and the pagination reads e.g. "1–100 of 292 entries". The size is part of the query keys used by the prefetcher. See `docs/ui-library.md`.

### Fixed

- Imports: the workers of an import job are now awaited as a group, so a failed or cancelled job only ends once every worker has finished unwinding. `asyncio.gather` returned at the first cancelled worker and left the rest closing their database sessions, which could race the engine being disposed at shutdown and, rarely, stall the event loop.

### Changed

- Library: *My groups* now renders each group like a franchise: a header (name linking to the group page, year, aggregate progress bar, "N of M entries match" when filters hide members) with all members below it as normal entry cards (status tints, behind/airing badges, season rows, per-entry controls), instead of one collapsed card. No API change; entries in no group, filters, hide-completed, page size and pagination are unchanged. The collapsed `GroupCard` was removed; member rows remain on the group page and manager. See `docs/groups.md` and `docs/ui-library.md`.
- Library: the status tab counts (All, Planning, Current, ...) now follow the selected media type. `GET /api/library/stats` takes an optional `type` that narrows `by_status` and `total` to that type; the type chips still count the whole library.
- Performance: the grouped library (`GET /api/groups/library`), `GET /api/groups` and the franchise listing no longer run a query per group or media item; a page of 24 groups with a status filter went from 246 to 46 SQL statements and the franchise listing from 318 to 27, with identical responses. Query-count regression tests guard this. JSON and text responses over 1 KB are now gzip-compressed (`Vary: Accept-Encoding`), and SQLite uses a 20 MB page cache and in-memory temp storage. See `docs/architecture.md#performance`.
- Navigation: a Sonarr-style layout with a dark left sidebar (logo, Home, Library, Groups, Search, Discover, Calendar, Stats, and Settings at the bottom) and a slim top header with theme toggle and sign-out; on small screens the sidebar is a slide-over menu behind a hamburger button. Settings now has tabs (*General*, *Automation*, *Import / export*, and *Integrations* for administrators) at `/settings/general`, `/settings/automation`, `/settings/import-export` and `/settings/integrations`; `/settings` goes to General and the old `/automation` and `/import-export` URLs redirect to their tabs. Non-admins opening the Integrations URL are sent to General. See `docs/frontend.md` and `docs/ui-settings.md`.

### Added

- Faster library: the other status tabs, media-type chips and the next page are prefetched in idle time (at most two requests at once, skipped offline, with Data Saver, on 2G and in hidden tabs) and on hover, focus or touch; listings are cached for a minute (ten minutes in memory) and stats for five, still refreshed after every change; a cold switch keeps the previous list, dims it and shows a thin progress bar (`aria-busy`, polite live region) instead of a blank panel, and the clicked tab highlights at once. Media pages are prefetched when the pointer rests on a card; covers decode asynchronously with explicit size, entry cards are memoized, and the offline cache is capped. See `docs/frontend.md#performance`.
- *UI scale* (*Settings > General > Display*): zoom the whole interface from 80% to 300% in this browser, applied before the first paint and remembered. Fixed pixel sizes (tab bar labels, sidebar width, stats chart labels) became rem so everything follows the scale.
- *Debug mode* (*Settings > General > Display*): a floating panel with the app version, the layout in use and what the browser reports (page and screen size, pixel ratio, touch, installed app, user agent), with a *Copy* button for bug reports; saved per browser, works in production. The mobile layout now fills the width on every touch-first device (forced mobile no longer leaves a 480px column when the page is laid out wider than the screen). See `docs/frontend.md#mobile-mode`.
- Mobile mode: a separate phone layout (bottom tab bar with Home, Library, Search, Calendar and More; slim top bar; single-column library with a *Filter and sort* bottom sheet; media page sections as accordions; forms as full-screen sheets; 44px touch targets and safe-area insets), chosen automatically (narrow viewport or a touch-first phone judged by its screen size, so *Desktop site* mode no longer leaves a narrow column; tablets and foldables get the desktop layout; reacting to resizes and rotation) and overridable under *Settings > General > Display > Layout* (Auto / Mobile / Desktop). The choice is stored per user as the new `ui_mode` preference (`GET` / `PATCH /api/me/preferences`, no migration) and mirrored in a `lumtracker_ui` cookie so the first paint is right; footers offer *Switch to desktop view* / *Switch to mobile view*. See `docs/frontend.md#mobile-mode`.
- *Refresh source data* (*Settings > Sources*) and *Refresh now* (media page): force a re-fetch of source data, bypassing the refresh policy (TTLs) and the providers' HTTP caches. A background job (one run at a time, any signed-in user, own library only, scope `all`, a media type or `needs_update` = manga without a MangaUpdates latest chapter) with polled progress (`POST`/`GET /api/library/refresh`: processed, updated, unchanged, failed, first errors and warnings), per-user source toggles respected, provider rate limits kept (items run one after another), failures of single items never abort it and no `new_unit_available` notifications for what it stores. `POST /api/media/{id}/refresh` does the same for one item. New `AggregationService.refresh(exclude=)` and `providers.client.bypass_caches()`. Existing manga pick up MangaUpdates ids and latest chapters after one run. See `docs/scheduler.md`.
- MangaUpdates provider `mangaupdates` (manga only, no key, enabled by default, switchable per user under *Settings > Sources*): the latest released chapter of running manga, for which AniList/MAL leave the chapter count empty and MangaDex only sets `lastChapter` once finished. New optional provider capability `latest_chapter` (`has_latest_chapter`, implemented for MangaUpdates and as a fallback for MangaDex, which reads the highest chapter number of its feed). The number is the highest chapter *number* seen (decimals kept for display, whole part counted, chapter 0 and one-shots ignored; volume-restart numbering is detected and declined), stored on `media` (`latest_chapter`, `latest_chapter_source`, `latest_chapter_at`, migration `0016`) with MangaUpdates preferred over MangaDex (field group `latest_chapter`), and feeds `library/released.py` so ongoing manga get a released count, `behind` badges and Home entries. API: the three fields on media summaries and the media page; UI: `ch. 1123 (MangaUpdates, 2 days ago)` next to the behind badge and as *Latest chapter* on the media page. Refreshed by the existing scheduler jobs (one request per second, cached). The response shapes are hand-written, not recorded from the live API. The MAL forum "Chapter N Discussion" cross-check is out of scope. See `docs/providers/mangaupdates.md`.
- Library *Hide completed* toggle, remembered in the library cookie (`hide_completed` query parameter on the library, franchise and grouped-library listings; `?hide=completed|none` overrides it for one view).

- Group page: a *Hide completed* button hides completed entries (`?hide=completed` in the URL); numbering and reordering still refer to the full group.

- MyAnimeList list imports fetch missing items through the official `mal` provider when it is configured and fall back to Jikan only when it is not.

- Library view, grouping, sort key and sort direction are remembered in a `lumtracker_library` cookie (replacing the two localStorage keys); URL parameters still override them for one view.

- Library: behind and airing indicators. Entries gained `behind` (released units minus the ones you completed, never negative, `null` when unknown) and media summaries `airing` and `next_release` (`{released_at, unit_number, season_number}` of the earliest future-dated unit), batched on the library list/detail, franchise and group responses. Cards, list rows and group members show an amber `3 behind`, a subtle `caught up` for airing shows and `Next: S02E05 in 2d 4h` (hidden for completed/dropped; exact date on hover and for screen readers); collapsed group cards sum `N behind`. See `docs/library.md` and `docs/frontend.md`.
- Home page: `/` (and the landing page after sign-in) is now a "Continue watching" page with compact cards for your current entries (cover, title, year, the next unit as `S02E05 - Title`, an "N behind" badge, a progress bar and a one-tap +1 that also works offline), plus new releases since your last visit, what is coming up this week and a few planned picks, each with an empty state. New `GET /api/home` computes it in a fixed number of queries; *Home* is first in the navigation. See `docs/home.md`.
- Where to watch: movies and series with a TMDB id show which services stream, rent or sell them in your country (Stream / Free / Ads / Rent / Buy logo chips and a *More options* link) on the media page, after the units and before the description. New optional provider capability `watch_providers` (`has_watch_providers`, implemented for TMDB, cached 12 hours), per-user `watch_region` preference (*Settings > Streaming*, `GET`/`PATCH /api/me/preferences`, no migration), `GET /api/watch/regions` and `GET /api/media/{id}/watch?region=XX` (empty result with a `reason` for no TMDB id, disabled source or missing key; 502/504 on outages). The required credit "Streaming data provided by JustWatch" is always shown. See `docs/streaming.md` and `docs/providers/tmdb.md`.
- Groups page: sort by name, recently updated, most or least complete, or number of entries (`?sort=` in the URL).
- Media page: sections now follow a fixed order: genres and tags, your library, groups, units (omitted when the work has none), description, also known as, credits, sources, then franchise, similar works and relations. Genres and tags are a chip row directly under the header and *Also known as* moved out of the header. See `docs/ui-media.md`.
- Library: multi-season series show one progress segment per season instead of a single bar (widths proportional to episode counts with a minimum, specials last and dimmed, labelled "Season 2: 5 of 12", with a compact `S1 12/12` legend) on library cards and group members; everything else keeps the single bar. Library entries gained an additive `media.year` (start date year, else season year) which is shown as "2023 · TV" on cards, list rows, group members and group cards. See `docs/frontend.md`.
- Progress is measured against the units that are out now, not the announced total: library entries and media summaries gained `units_out` next to `unit_count`, per-season counts, group totals and progress bars use it, and completing a still-airing show fills progress to what is out. When a new episode (or chapter) comes out, or a scheduled release date passes, a `completed` entry that has not consumed it moves back to `current` (16/16 completed becomes 16/17 watching) through the existing `detect_new_units`/refresh jobs, without extra notifications. See `docs/library.md` and `docs/scheduler.md`.

- Library: a Sonarr-style per-season split. Series with real seasons get an expand chevron on their grid card / list row that lists each season (specials last) with episodes done/total, a labelled progress bar, a not started / watching / completed badge, the season score and first-release year, and a quick *Watched* / *Unwatch* button. Library list, detail and franchise responses carry a batched `seasons` summary (empty for seasonless media such as anime), and `POST /api/library/{id}/seasons/{n}/units` marks a whole season (0 = specials) watched or unwatched. See `docs/library.md` and `docs/frontend.md`.
- Groups are the default library view: your own groups appear as collapsed cards unless you turn them off (*My groups* toggle, `group=none`) or pick franchise grouping; the choice is remembered per browser and users without groups see the unchanged plain library. Group members (library card and group page) now show a progress bar and can be edited in place: -1/+1 progress, status, score, open and remove, with group totals updating immediately. See `docs/groups.md`.
- Library: a progress bar on every entry (completed / total units, full when completed, striped when the total is unknown, accessible `progressbar`) and a quick media-type filter row with counts that combines with status, search and sort and lives in the URL (`type=`). See `docs/frontend.md`.
- Series seasons: the media page groups episodes under collapsible "Season N" / "Specials" headings with per-season progress bars, "Mark season watched", a season jump bar and `S02E05`-style unit labels. Each season can be scored on its own (`PUT`/`DELETE /api/library/{id}/seasons/{n}/score`, `season_scores` on the entry detail, new table `library_season_score`, migration `0014`); the overall score is unaffected. Season scores are included in the JSON backup export/import. Notifications gained a season-aware `$labels` template variable (now the default template, identical output for unseasoned units), `unit_seasons` in the webhook payload and `season_numbers` on the `NewUnitAvailable` event.
- `.env.example` and compose placeholders for the timezone, secret key, setup token and provider keys (TMDB, MyAnimeList). An empty `LUMTRACKER_AUTH__SETUP_TOKEN` now means no token.
- MyAnimeList provider `mal` (official API v2, needs a Client ID via `providers.mal.client_id` / `LUMTRACKER_PROVIDERS__MAL__CLIENT_ID`; reported as disabled until set, like TMDB): anime and manga search, details, relations, seasonal/ranking discovery and recommendations. Providers can now declare their credential option (`credential_option`) and a `default_priority`. See `docs/providers/mal.md`.
- Jikan `force_ipv4` option: connect over IPv4 only, for hosts where `ConnectTimeout` is caused by a dead IPv6 route.

- Title language: a per-user setting (*Settings > Display*, `GET`/`PATCH /api/me/preferences`, migration `0013`) for which title of a work is shown: English (default; falls back to romaji, then the stored title), Romaji, Native or the provider's default. It is applied server side in the library, media page, search and discovery results, calendar and iCal feed, franchise views, stats recap, relink preview, import preview and automation notifications, and `sort=title` orders by the displayed title. Search hits now carry the English/romaji/native titles of every provider so the choice also applies before a work is added; the media page lists the other titles as *Also known as*. Responses gained `original_title` (the stored title). See `docs/titles.md`.
- Per-user metadata sources: a *Settings* page with a Sources section to switch each provider off for yourself (search and discovery skip it, other users are unaffected; the server configuration still wins), a *Test* button showing latency or the error, `GET /api/sources`, `PUT /api/sources/{provider}`, `POST /api/sources/{provider}/test` and a `providers` parameter on `GET /api/search` (migration `0012`). See `docs/sources.md`.
- Progressive web app: web manifest and icons, a minimal service worker caching only the app shell (never API data), theme-color for light/dark, a dismissible install hint, an offline banner with the last-loaded library shown read-only (persisted per user, cleared on sign-out), and an offline queue that replays quick +1 changes in order with duplicate protection and visible rejection notices. The backend serves `/sw.js` and the manifest with the right headers. See `docs/pwa.md`.
- Discovery: `GET /api/discover` (seasonal chart, trending, popular, "because you liked X") built from an optional provider capability (`discover` / `recommendations`, implemented for AniList, Jikan and TMDB), never listing works already in the library or franchise, with per-provider status and a short cache; Discover page and a "Similar works" block on the media page. See `docs/discovery.md`.
- Library groups: user-defined, ordered and labelled groups that combine entries of any media type into one series (`/api/groups`, migration `0015`), with aggregate progress, a group manager (create, rename, delete, drag or up/down reorder, labels, cover, search to add), a *Groups* block on the media page, a library *Group* toggle that collapses each group into one card, a *Suggest from franchise* action, and groups in the JSON backup. See `docs/groups.md`.
- Franchise grouping: `GET /api/media/{id}/franchise` and `GET /api/library/franchises` group sequels, side stories and adaptations (computed from stored relations, ordered by prequel/sequel chains then start date, capped at 100 works), with a Franchise block on the media page and a "Group by franchise" toggle in the library.
- Scrobbling: Jellyfin (`PlaybackProgress`/`PlaybackStop`) and Plex (`media.scrobble`/`media.stop`)
  playback webhooks now mark exactly the played episode/movie watched, idempotently and under the
  instance's direction and conflict policy. New per-instance settings `scrobble` (on by default) and
  `scrobble_threshold` (default 90 %), plus an optional Plex account filter.
- Subscribable iCalendar feed of upcoming releases (`GET /api/calendar.ics?token=...`) with a per-user, hashed, revocable feed token managed from the Calendar page (migration `0010`).
- Mismatch fixer: `POST /api/library/{id}/relink` and a "Wrong match?" action on the media page re-link a
  library entry to a different work, keeping status, score, notes and progress (per-unit progress is
  remapped by season/number, unmappable units are reported) and merging safely into an existing entry.
- Stats page and `GET /api/stats`: time watched, chapters read, status/genre/score/studio/author
  breakdowns, activity over time, a year filter and a yearly recap, with accessible charts.
  See `docs/stats.md`.
- Release-aware automation: opt-in per-user rules that, on a new episode/chapter of a tracked item, send a notification
  and/or ask Sonarr/Radarr to search for it, exactly once and without ever blocking the event bus (`/api/automation`,
  Automation page, `rules_only` notification channels, `supports_search` connector capability). See `docs/automation.md`.
- Provider diagnostics: timeout log lines now name the failing phase (connect or read), the attempt,
  the elapsed time and the limit; unhealthy and slow responses are logged with status, server
  headers and a body excerpt; a DNS/IPv6 report is logged after a network failure; and
  `python -m lumtracker.providers.diagnose` tests DNS, TCP and HTTPS for every source.
- Step-by-step tutorial for writing an integration (a tested Jellyfin example connector in
  `docs/examples/`), linked from the contributing guide and the reference.
- Documentation: installation guide, configuration reference, FAQ, contributing guide and a
  refreshed README.
- Sonarr and Radarr integrations: import the library (matched by TVDB/TMDB/IMDb id, unmatched
  items reported), add and monitor tracked series, anime and movies from LumTracker
  (idempotent, conflict policy aware), and show download availability, per-episode state and an
  "Open in Sonarr/Radarr" link on the media page. See `docs/integrations/`.
- Movies and series: TMDB provider (API key via `providers.tmdb.api_key`, v3 key or v4
  token), `movie`/`series` tabs, filters and calendar entries, single-unit "Watched" tracking
  for films and season-grouped episodes for series, without any database migration.
- Integration framework: `Integration` connector interface with auto-loaded registry and contract
  tests, instances with direction and conflict policy (LumTracker/remote/newest wins), encrypted
  credential storage (Fernet, key from `LUMTRACKER_SECRET_KEY` or a generated key file), sync
  engine with per-instance locking, per-item error isolation and a sync log, scheduler job,
  `IntegrationSyncFinished` event, admin API and a public secret-authenticated webhook endpoint.
- Jellyfin integration (#27): two-way per-episode/movie watch state for tracked movies and
  series, matching by tvdb/tmdb/imdb ids with a never-guessing title fallback, conflict policies,
  Webhook-plugin updates, "Play in Jellyfin" links and episode availability.
- Plex integration (#28): the same for Plex (token header auth, library sections, scrobble /
  unscrobble, Plex Pass webhooks, "Play in Plex"), plus plex.tv PIN login helpers.
- Integration webhooks accept `multipart/form-data` with a JSON `payload` field (Plex).
- Integrations settings page (`/settings/integrations`, administrators only).
- Release calendar (`GET /api/calendar`) and new-units feed (`GET /api/feed/new`).
- Calendar UI: timezone-aware week view and a "new since last visit" feed.
- Release pipeline publishing multi-arch (amd64/arm64) Docker images to GHCR.
- Backend skeleton: configuration, structured logging, error envelope, health endpoint.
- SQLite database layer with automatic Alembic migrations.
- Media-type-agnostic domain model (media, units, library entries, progress).
- CI: lint, strict typing, tests with a 90% coverage floor on Python 3.12/3.13, wheel
  packaging check, Docker image smoke test, and a single `CI passed` gate.
- Metadata provider framework: provider interface, registry, shared HTTP client with retry,
  rate limiting and caching, reusable contract tests.
- AniList, MangaDex and Jikan (MyAnimeList) providers.
- Authentication: secure-by-default API, local accounts (Argon2id, sessions, login throttling,
  CSRF origin check), reverse-proxy header mode, API keys and admin user management.
- Library API: per-user entries with status, score and progress, coherent status/progress
  rules, bulk unit marking, filtering, search, sorting, pagination and statistics.
- Metadata aggregation: cross-provider matching, field-level merge, status-based refresh
  policy and an SSRF-hardened local image cache.
- Search API (`GET /api/search`) fanning out to all providers with per-provider timeouts and
  status, media detail (`GET /api/media/{id}`), and adding to the library by provider
  reference (`POST /api/library`).
- Search UI: debounced URL-synced search with media-type tabs, per-provider status strip,
  result cards and add-to-library with a status picker.
- In-process scheduler (APScheduler) with refresh jobs for tracked releasing items, persisted
  job state that survives restarts, an internal event bus emitting `new_unit_available`
  exactly once per new episode/chapter, and admin endpoints to inspect and trigger jobs.
- Notifications: webhook, Discord and ntfy channels with per-channel event and media-type
  filters, templates, delivery status and a test-send endpoint. HTTP client request logging is
  silenced so secret URLs never reach the logs.
- Frontend scaffold: React/TypeScript/Vite/Tailwind app served by the backend, typed API client
  generated from OpenAPI, sign-in and first-run setup, auth guard, light/dark theme and a
  responsive shell, with unit tests.
- CI now runs on pushes to every branch (except Dependabot's); the release workflow gained a
  manual dry run that builds the multi-arch image without publishing.
- Integrations can describe a media item: a "Connected services" panel on the media page
  shows deep links and availability from enabled connectors (`GET /api/media/{id}/integrations`).
- Dependabot for Actions, backend dependencies, Docker and (later) npm.
- Library UI: status tabs with counts, type/genre/title filters, sorting, pagination, grid/list
  views, quick progress +1, score and status editing, synced to the URL.
- Media detail UI (`/media/:id`): metadata, aliases, credits, sources, relations, library
  panel (add, edit, remove) and a windowed unit list with per-unit and mark-up-to-here tracking.
- Import and export: MyAnimeList XML (anime and manga lists), AniList (JSON file or username) and
  native JSON backups (`GET /api/export`, `POST /api/import/{preview,commit,backup}`), with a
  dry-run preview, conflict policies, size/entry limits, XXE-safe XML parsing, and background
  import jobs with progress (`GET /api/import/jobs/{id}`).
- Import / export UI (`/import-export`): backup download and a four-step import wizard with a
  reviewable preview and a live progress bar.

### Changed

- **Existing users now see English titles by default** (the new `title_language` default is `english`); works without an English title fall back to romaji and then to the stored title as before. Choose *Provider default* in Settings to keep the old behaviour.
- External ids are now unique per `(provider, media_type, id)`; MAL anime and manga ids overlap.
- Releases now run the full CI workflow first and only publish if it passes.

### Fixed

- The search provider strip no longer repeats the reason ("timed out - timed out").
- Jikan/MyAnimeList searches no longer time out when the service is slow: the provider call was cut off
  at 15 s, before its retries could run. Provider HTTP calls now have their own overall deadline
  (25 s, Jikan 28 s) with per-attempt timeouts capped to the time left, the default
  `aggregation.provider_timeout` is 30 s, Jikan gained `timeout_seconds`, `retries` and
  `deadline_seconds` options, and timeout messages now state the limit that was hit.
- Multi-arch image build: the frontend stage now runs on the build host's architecture instead of under
  QEMU, which crashed with SIGILL when publishing.

[Unreleased]: https://github.com/JeroenLam/LumTracker/compare/v0.4.2...HEAD
[0.4.2]: https://github.com/JeroenLam/LumTracker/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/JeroenLam/LumTracker/compare/v0.4.0...v0.4.1
[0.3.0]: https://github.com/JeroenLam/LumTracker/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/JeroenLam/LumTracker/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/JeroenLam/LumTracker/releases/tag/v0.1.0
