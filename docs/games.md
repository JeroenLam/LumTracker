# Games (board games)

Board games are **not** `Media`. They have their own tables, all per user (see
[modules.md](modules.md) and [architecture.md](architecture.md#modules)). This page describes the
data model, the rules for plays, the REST API and the [UI](#ui). Statistics:
[games-stats.md](games-stats.md).

Code: models in `lumtracker/models/games.py`, rules in `lumtracker/games/service.py`, the API in
`lumtracker/games/router.py` and `schemas.py`, migration `0017_games`.

## Using the Games module

- **Add a game.** Open **Games > Games** and choose *Add game*. Search BoardGameGeek and pick a result
  (expansions are flagged, and a game you already have shows *Already added*), or use the manual form.
  A BGG search needs the BGG token (see [install.md](install.md#2-add-provider-keys-optional)); without
  it the screen says so and offers the manual form, and manual games always work.
- **Log a play.** Use *Log a play* on the Games home or a game's page, or open `/games/plays/new`. Pick
  the game and the date (it defaults to now), then add the players. The "me" player is selected by
  default; other players are added from the list or created inline. For a competitive play enter each
  player's score or rank, and mark the winner if you want to state it. A line under the form shows who
  wins by the [rules below](#who-won). For a cooperative play choose *Won* or *Lost* once.
- **Players.** **Games > Players** lists "me" first, then your other players. You can add, rename,
  colour, archive and merge players. A player with plays cannot be deleted, so archive them. "Me" cannot
  be archived, merged away or deleted.
- **Archive a game** you no longer play instead of deleting it. A game with plays cannot be deleted
  (the screen explains this), so its history stays.
- **Statistics.** **Games > Stats** (`/games/stats`) shows your win and loss figures, head-to-head
  records and activity. The definitions are in [games-stats.md](games-stats.md).

## Data model

| Table | Columns | Notes |
|---|---|---|
| `game` | `id`, `user_id`, `name`, `year`, `image_url`, `bgg_id`, `min_players`, `max_players`, `playing_time_minutes`, `weight`, `designers` (JSON list), `categories` (JSON list), `source` (`bgg` or `manual`, no CHECK), `notes`, `archived`, `created_at`, `updated_at` | unique `(user_id, bgg_id)`; manual games have no `bgg_id` and never collide |
| `player` | `id`, `user_id`, `name`, `colour`, `archived`, `is_me`, `created_at` | name unique per user ignoring case; at most one `is_me` per user |
| `play` | `id`, `user_id`, `game_id`, `played_at`, `duration_minutes`, `location`, `notes`, `cooperative`, `created_at`, `updated_at` | indexes `(user_id, game_id)` and `(user_id, played_at)` for the stats |
| `play_result` | `id`, `play_id`, `player_id`, `score`, `rank`, `is_winner`, `team` | unique `(play_id, player_id)`; `rank >= 1`; index on `player_id` |

Deletion behaviour:

- Deleting a user removes all their games, players, plays and results (`CASCADE`).
- Deleting a play removes its results (`CASCADE`).
- A game with plays and a player with results cannot be deleted (`RESTRICT`). Archive them instead
  (`archived`), so history is never lost by accident.

### The "me" player

Every result links to a player, so the application user is represented by a special player with
`is_me = true`. It is created lazily by `get_or_create_me(session, user)`, named after the user's
username, and the service refuses to delete it. A partial unique index on `player(user_id)` where
`is_me` guarantees one per user. The case-insensitive name index is an expression index
(`lower(name)`); Alembic cannot compare those on SQLite, so autogenerate skips it with a warning.

## Rules

Enforced in `lumtracker/games/service.py` (`validate_play`, `resolve_results`, `winners_of`,
`create_play`) and covered by tests. The database additionally enforces result uniqueness and
`rank >= 1`.

- A play needs at least one result, and a player appears at most once per play.
- `rank` must be 1 or higher, `score` must be a finite number.
- A play, its game and all its players must belong to the same user.

### Who won

`is_winner` is always stored as a concrete boolean, so statistics read it directly. When a play is
created, `resolve_results` derives it from what was submitted (`is_winner` may be left unset):

Competitive plays (`cooperative = false`), the first rule that applies:

1. **Explicit**: if any result states `is_winner`, exactly the players marked true win (unset
   counts as false). An explicit value always wins out over ranks and scores.
2. **Rank**: otherwise everyone with the best (lowest) `rank` wins.
3. **Score**: otherwise everyone with the highest `score` wins. (For games where the lowest score
   wins, state the winner or the ranks.)
4. Otherwise nobody is recorded as a winner (for example an unfinished game).

Ties are allowed: several winners, equal ranks and equal scores all stand. `rank` and `score` are
stored as given, never rewritten. `team` is informational only (use an explicit `is_winner` or
equal ranks to let a team win together).

Cooperative plays (`cooperative = true`): all results share one outcome. The submitted `is_winner`
values must agree (all true = the group won, all false = lost); players that leave it unset take
that value, and at least one must state it. Ranks are not allowed; scores may be recorded.

## API

Everything is under `/api/games`, needs a session or token like the other routers, and only ever
shows the signed-in user's data (another user's ids answer 404). Errors use the usual
`{"error": {"code", "message", "details"}}` envelope. The list endpoints return
`{items, total, limit, offset}` (`limit` 1 to 200, default 50).

Fixed paths (`stats`, `players`, `plays`, `search-bgg`, `from-bgg`) take precedence over `/{id}`.

### Games

| Endpoint | Notes |
|---|---|
| `GET /api/games` | Query: `q` (name contains, case-insensitive), `archived` (`exclude` default, `include`, `only`), `sort` (`name`, `last_played` newest first, `plays` most first, `year` newest first), `limit`, `offset`. Each item carries `play_count`, `last_played_at`, `my_play_count` and `my_wins` (plays the "me" player took part in / won), computed with grouped queries |
| `GET /api/games/{id}` | One game, same shape |
| `POST /api/games` | Manual game: `name` plus optional `year`, `image_url`, `min_players`, `max_players` (min <= max), `playing_time_minutes`, `weight` (1 to 5), `designers`, `categories`, `notes`. `source` is `manual` |
| `GET /api/games/search-bgg?q=` | BoardGameGeek search: `{items: [{bgg_id, name, year, is_expansion, already_added, game_id}]}` |
| `POST /api/games/from-bgg` | `{bgg_id}`: fetches the details (`get_bgg_client(settings)`) and stores them with `source = bgg`. **409** when it is already one of the user's games: error `details` is `{"game_id": <existing id>}` (BGG is not called) |
| `PATCH /api/games/{id}` | Any of the create fields; omitted stays, `null` clears an optional field |
| `POST /api/games/{id}/archive`, `/unarchive` | Toggle `archived` (archived games are hidden from the default list) |
| `DELETE /api/games/{id}` | 204; **409** if the game has plays (archive instead) |
| `POST /api/games/{id}/refresh-bgg` | Re-fetch a BGG game's details; notes and archive flag are kept; 422 for manual games |
| `GET /api/games/{id}/plays` | Plays of the game, newest first |

BGG errors: unknown id 404; not configured or token rejected **503** (the message says that adding
games manually still works); rate limited 429; network, 5xx or malformed answers 502.

### Statistics

`GET /api/games/stats` (query `year`, `game_id`, `player_id`, `include_archived`): totals, head to head against "me", per game, per player and activity. See [games-stats.md](games-stats.md).

### Players

| Endpoint | Notes |
|---|---|
| `GET /api/games/players` | `archived` as above. "Me" comes first (created on first use), then by name. Items: `id, name, colour, archived, is_me, created_at, play_count`. Head-to-head records are in the [statistics](games-stats.md) |
| `POST /api/games/players` | `{name, colour?}`; **409** if the name exists ignoring case |
| `PATCH /api/games/players/{id}` | `name` (case-insensitive uniqueness, 409), `colour` (`null` clears), `archived`. "Me" cannot be archived (409) |
| `DELETE /api/games/players/{id}` | 204; **409** for "me" or a player with results (archive instead) |
| `POST /api/games/players/{id}/merge` | `{into_id}`: results of this player move to `into_id` and this player is deleted. Answers `{player, moved_results, combined_results}` |

Merging when a play holds both players: their two results become one on the target (no 409):
winner if either won, the better (lower) rank, the target's score and team with the source's
filling gaps. "Me" can be the target but never the merged-away player (409); merging a player
into itself is 422.

### Plays

| Endpoint | Notes |
|---|---|
| `POST /api/games/plays` | `{game_id, played_at, duration_minutes?, location?, notes?, cooperative?, results: [{player_id, score?, rank?, is_winner?, team?}]}` |
| `GET /api/games/plays` | Newest first. Query: `game_id`, `player_id` (plays that player took part in), `from`, `to` (inclusive, on `played_at`), `limit`, `offset` |
| `GET / PATCH / DELETE /api/games/plays/{id}` | PATCH takes any create field; `results`, when given, **replaces** the list. Changing only `cooperative` re-checks the stored results. The winners are always re-derived by the rules above |

A play is returned as `{id, game_id, game_name, played_at, duration_minutes, location, notes,
cooperative, created_at, updated_at, results: [{player_id, player_name, score, rank, is_winner,
team}], winners: [{player_id, player_name}]}`, results ordered by rank. A rule violation (no
results, a player twice, rank below 1, a co-op without or with mixed outcome, ranks in a co-op) is
a 422 with a message; an unknown or foreign `game_id` or `player_id` in a body is a 422 too.

## UI

Code: `frontend/src/features/games/`. Routes under `/games` (nav entries in `modules/registry.ts`;
Home, Games, Players and Log play are mobile tabs):

| Route | Screen |
|---|---|
| `/games/home` | Counts, "Log a play", the ten latest plays with winners |
| `/games/library` | Games grid: search, sort (name, last played, most played, year), archived toggle, pagination (24), play count, last played, my wins; *Add game* |
| `/games/:id` | Details, BGG link, play history, Log a play (game preselected), edit, archive/unarchive, refresh from BGG, delete (disabled with an explanation once the game has plays) |
| `/games/players` | "Me" first; add, rename, colour, archive/unarchive, merge dialog, delete (only without plays). "Me" has no archive, merge or delete controls |
| `/games/stats` | [Stats page](#stats-page): win/loss figures against you, per game and player, activity |
| `/games/plays/new`, `/games/plays/:id/edit` | The play form (`?game=` and `?player=` preselect) |

### Stats page

`/games/stats` (`features/games/GamesStatsPage.tsx`, nav entry *Stats*, under *More* on mobile) shows
`GET /api/games/stats` with `include_archived=true`. Filters live in the URL: `?year=` (Period, the
API's `available_years` plus *All time*), `?game=` and `?player=` (opponent); *Clear filters* resets
them. Sections: overview cards (plays, hours as `3h 15m`, my W-L-D with the win rate or a dash,
cooperative record, most played game, undecided plays with an explanation); **Head to head** (one row
per opponent: plays together, me - them - draws with "neither" in a tooltip, my and their win rate, a
two-sided rate bar with text alternative, signed current streak in words and best streaks,
cooperative record kept apart, last played; sortable by plays, win rates and last played, default
plays descending; a row expands to the per-game split `games[]`); **By game** (sortable, a game name
sets `?game=`); **Players**; **Activity** (plays per month with a year, per year otherwise, most
played games, frequent opponents). With no plays the page invites you to log the first one; without a
"me" player it says so and hides the personal figures. In mobile mode tables become stacked cards
with a *Sort by* select and 2.75rem controls.

*Add game* offers a BoardGameGeek search (results flag expansions and "Already added") and a manual
form. A 503 from BGG (no token, token rejected) shows the server's message and a button to the
manual form. "Powered by BoardGameGeek" with a link is shown in the BGG search, on games with a
`bgg_id` and on the games list when it shows such a game (required by BGG's terms, see
[providers/bgg.md](providers/bgg.md)).

The play form defaults to now and to the "me" player; players are added from the list or created
inline. Each competitive row has score, rank and a *Winner* mark; a live line shows who wins by the
rules above (marks, else best rank, else highest score). Marks are sent only when someone is marked;
otherwise the server derives the winner. When editing, winners that ranks or scores already explain
are not pinned as marks. Cooperative plays hide ranks and marks and show one *Won / Lost* choice.
`playForm.ts` mirrors the server rules (a player, a game, no duplicates, rank 1 or higher, numeric
scores); the server's 422 text is shown too.

## Importing from BoardGameGeek

A BGG user's owned games and logged plays can be imported through the import wizard
(*Settings > Import and export*, source *BoardGameGeek*) or `POST /api/import/bgg/preview` and
`/commit`. Players are created by name, results carry the score and the win flag, and your own
name maps to the "me" player. See [import-export.md](import-export.md#boardgamegeek-games-and-plays)
for the mapping, limits and caveats (it needs the BGG token and is fixture-tested only).

## Backup

The JSON backup (`GET /api/export`, `POST /api/import/backup`) includes games, players, plays and
results in its `games` section (backup version 2); restoring matches games by BGG id or name,
players by name and plays by game, time and players. See
[import-export.md](import-export.md#native-backup).
