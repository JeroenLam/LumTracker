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
  it the screen says so and offers the manual form, and manual games always work. BGG games are
  board games; the manual form takes any [kind](#kinds).
  The *Search Steam* tab finds computer games on the Steam store (no key; a game already in your games
  shows *Already added*). A Steam game is added as a computer game (kind `video`) with its cover,
  release year, developers and store link. See [providers/steam.md](providers/steam.md). A Steam search
  that is switched off in *Settings > Sources* says so and offers the manual form.
- **Log a play.** Use *Log a play* on the Games home or a game's page, or open `/games/plays/new`. Pick
  the game and the date (it defaults to now), then add the players. The "me" player is selected by
  default; other players are added from the list or created inline. For a competitive play enter each
  player's score or rank, and mark the winner if you want to state it. A line under the form shows who
  wins by the [rules below](#who-won). For a cooperative play choose *Won* or *Lost* once.
- **Play groups.** Keep separate sets of plays, for example one per friend group, so that win rates
  are counted per group. **Games > Players** has a *Groups* section to add, rename, colour, archive
  and delete groups. Each player has a *Group* picker there too, and the form for a new player takes an
  optional group. The play form has a *Group* select: when all the players of the play share one group
  tag, the form prefills that group and says so (*Group inferred from the players*); otherwise it
  starts in the group of the last play you saved in that browser. Each play shows its group. Deleting a group keeps its plays, which then
  belong to no group. Statistics per group: [games-stats.md](games-stats.md#play-groups).
- **Players.** **Games > Players** lists "me" first, then your other players. You can add, rename,
  colour, archive and merge players. A player with plays cannot be deleted, so archive them. "Me" cannot
  be archived, merged away or deleted.
- **Kinds.** Each game is a board game, a computer or console game, a web game or another kind of
  game. The kind is shown on cards and the game page, can be changed when editing a game (plays are
  not touched) and filters the library and the statistics. See [Kinds](#kinds).
- **Archive a game** you no longer play instead of deleting it. A game with plays cannot be deleted
  (the screen explains this), so its history stays.
- **Statistics.** **Games > Stats** (`/games/stats`) shows your win and loss figures, head-to-head
  records and activity. Each player has a stats page (`/games/players/:id/stats`, from the Players
  page, the head-to-head table and the play lists). The definitions are in [games-stats.md](games-stats.md).

## Kinds

Every game has a `kind`: **Board game** (`board`, the default), **Computer game** (`video`: computer
or console games), **Web game** (`web`: browser games such as GeoGuessr) or **Other** (`other`). The
kind is a label and a filter. It never changes how a play is validated, who wins or what a statistic
means; the [rules](#rules) and [statistics definitions](games-stats.md) are the same for every kind.

| Kind | Added by | Typical plays |
|---|---|---|
| `board` | BoardGameGeek search, or the manual form | Competitive plays with winners, or cooperative plays (everyone wins or loses together) |
| `video` | Steam search (computer games), or the manual form | Competitive plays with scores or ranks, or cooperative ones; a solo run is a single participant |
| `web` | Manual form only | Score-only rounds: enter each player's round score and the highest score wins ([Who won](#who-won), step 3). Ties are allowed |
| `other` | Manual form only | Anything else; a play with no scores and no winner is valid and counts as *undecided* |

Rules that apply to all kinds:

- **Score-only plays** (a score per player, no winner marked, no rank) are valid. The highest score
  wins, and a tie gives several winners.
- **Undecided plays** (no scores, no winner, no rank) are valid. Nobody is a winner, and the play
  counts as played but as neither win, loss nor draw (see [games-stats.md](games-stats.md#definitions)).
- **Single-participant plays** (one player, for example a solo run) count as played. A lone
  participant who is a winner counts as a win, as in the existing rule (a draw needs two or more); a
  lone participant who is not a winner is undecided.
- **Editing the kind** changes only the game. Its plays, results and statistics keep their values,
  except that the kind filter of the statistics now puts the game under its new kind.
- The `kind` must be one of the four values; any other value is a 422 from the API.

## Data model

| Table | Columns | Notes |
|---|---|---|
| `game` | `id`, `user_id`, `name`, `kind` (`board`, `video`, `web` or `other`, default `board`, no CHECK), `year`, `image_url`, `bgg_id`, `steam_app_id`, `min_players`, `max_players`, `playing_time_minutes`, `weight`, `designers` (JSON list), `categories` (JSON list), `source` (`bgg`, `steam` or `manual`, no CHECK), `notes`, `archived`, `created_at`, `updated_at` | unique `(user_id, bgg_id)`; manual games have no `bgg_id` and never collide. `steam_app_id` (migration `0022`) is unique per user the same way (`uq_game_user_steam`), see [providers/steam.md](providers/steam.md). `kind` was added by migration `0021` (existing games become `board`) |
| `player` | `id`, `user_id`, `name`, `colour`, `archived`, `is_me`, `group_id`, `created_at` | name unique per user ignoring case; at most one `is_me` per user; `group_id` is the player's group tag (nullable, foreign key to `play_group` with `ON DELETE SET NULL`, index `ix_player_group_id`; migration `0024`, no backfill) |
| `play_group` | `id`, `user_id`, `name`, `colour`, `archived`, `created_at` | name unique per user ignoring case (`lower(name)` index, like players); up to 64 characters |
| `play` | `id`, `user_id`, `game_id`, `group_id`, `played_at`, `duration_minutes`, `location`, `notes`, `cooperative`, `created_at`, `updated_at` | `group_id` is nullable (no group) and a foreign key to `play_group` with `ON DELETE SET NULL`; indexes `(user_id, game_id)`, `(user_id, played_at)` and `(user_id, group_id)` |
| `play_result` | `id`, `play_id`, `player_id`, `score`, `rank`, `is_winner`, `team` | unique `(play_id, player_id)`; `rank >= 1`; index on `player_id` |

Deletion behaviour:

- Deleting a user removes all their games, players, plays and results (`CASCADE`).
- Deleting a play removes its results (`CASCADE`).
- Deleting a play group sets `play.group_id` to NULL: its plays are kept and become untagged.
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
- A play, its game, all its players and its group (if any) must belong to the same user.
- A play belongs to at most one group or none. Players are shared: a person can play in several
  groups, and each play counts only in its own group.
- An archived group can still be given to a play (history stays tagged); it is only hidden from the
  pickers unless a play is already in it.

### Who won

`is_winner` is always stored as a concrete boolean, so statistics read it directly. When a play is
created, `resolve_results` derives it from what was submitted (`is_winner` may be left unset):

Competitive plays (`cooperative = false`), the first rule that applies:

1. **Explicit**: if any result states `is_winner`, exactly the players marked true win (unset
   counts as false). An explicit value always wins out over ranks and scores.
2. **Rank**: otherwise everyone with the best (lowest) `rank` wins.
3. **Score**: otherwise everyone with the highest `score` wins. (For games where the lowest score
   wins, state the winner or the ranks.) When every result has a score and no rank, the ranks are
   also derived (see below).
4. Otherwise nobody is recorded as a winner (for example an unfinished game).

Ties are allowed: several winners, equal ranks and equal scores all stand. `rank` and `score` are
stored as given, never rewritten, except that a score-only play gets its ranks derived. `team` is
informational only (use an explicit `is_winner` or equal ranks to let a team win together).

**Ranks from scores.** A competitive play where every result has a `score` and no result has a
`rank` or an explicit `is_winner` stores a `rank` per player, derived from the scores with
competition ranking: the higher score is better, and tied scores share a rank, so scores 9, 9, 4
give ranks 1, 1, 3. The derived rank is stored like a submitted one (the same as a ranked play), so
the play lists its results by rank and its placement figures are the same as if those ranks had
been entered. A play with some scores missing gets no derived rank, and nothing is migrated: plays
logged before this rule keep `rank` empty. Note that the stored ranks also feed the average rank on
the statistics pages.

Cooperative plays (`cooperative = true`): all results share one outcome. The submitted `is_winner`
values must agree (all true = the group won, all false = lost); players that leave it unset take
that value, and at least one must state it. Ranks are not allowed; scores may be recorded.

## API

Everything is under `/api/games`, needs a session or token like the other routers, and only ever
shows the signed-in user's data (another user's ids answer 404). Errors use the usual
`{"error": {"code", "message", "details"}}` envelope. The list endpoints return
`{items, total, limit, offset}` (`limit` 1 to 200, default 50).

Fixed paths (`stats`, `players`, `plays`, `groups`, `search-bgg`, `from-bgg`, `search-steam`, `from-steam`) take precedence over `/{id}`.

### Games

| Endpoint | Notes |
|---|---|
| `GET /api/games` | Query: `q` (name contains, case-insensitive), `archived` (`exclude` default, `include`, `only`), `kind` (only games of that kind), `sort` (`name`, `last_played` newest first, `plays` most first, `year` newest first), `limit`, `offset`. Each item carries `play_count`, `last_played_at`, `my_play_count` and `my_wins` (plays the "me" player took part in / won), computed with grouped queries |
| `GET /api/games/{id}` | One game, same shape |
| `POST /api/games` | Manual game: `name`, `kind` (default `board`), plus optional `year`, `image_url`, `min_players`, `max_players` (min <= max), `playing_time_minutes`, `weight` (1 to 5), `designers`, `categories`, `notes`. `source` is `manual` |
| `GET /api/games/search-bgg?q=` | BoardGameGeek search: `{items: [{bgg_id, name, year, is_expansion, already_added, game_id}]}` |
| `POST /api/games/from-bgg` | `{bgg_id}`: fetches the details (`get_bgg_client(settings)`) and stores them with `source = bgg` and `kind = board`. **409** when it is already one of the user's games: error `details` is `{"game_id": <existing id>}` (BGG is not called) |
| `GET /api/games/search-steam?q=` | Steam store search (apps only): `{items: [{app_id, name, already_added, game_id}]}`. 503 when Steam is off for the user or the server. See [providers/steam.md](providers/steam.md) |
| `POST /api/games/from-steam` | `{app_id}`: fetches the app's details and stores them with `source = steam` and `kind = video`. **409** when it is already one of the user's games (`details` holds `game_id`; the store is not called). **422** when the app is not a game (DLC, demo, ...). 404 for an unknown app |
| `PATCH /api/games/{id}` | Any of the create fields; omitted stays, `null` clears an optional field (not `kind`, which must be one of the four values). A refresh from BGG keeps the kind |
| `POST /api/games/{id}/archive`, `/unarchive` | Toggle `archived` (archived games are hidden from the default list) |
| `DELETE /api/games/{id}` | 204; **409** if the game has plays (archive instead) |
| `POST /api/games/{id}/refresh-bgg` | Re-fetch a BGG game's details; notes and archive flag are kept; 422 for manual games |
| `POST /api/games/{id}/refresh-steam` | Re-fetch a Steam game's details from the store (the cache is bypassed); the kind, notes and archive flag are kept; 422 for games not from Steam |
| `GET /api/games/{id}/plays` | Plays of the game, newest first |

BGG errors: unknown id 404; not configured or token rejected **503** (the message says that adding
games manually still works); rate limited 429; network, 5xx or malformed answers 502.

Steam errors: unknown app 404; Steam switched off for the user or the server **503** (with the
reason); rate limited 429; network, 5xx, throttled or malformed answers 502. Details are in
[providers/steam.md](providers/steam.md#errors).

### Statistics

`GET /api/games/stats` (query `year`, `game_id`, `player_id`, `include_archived`, `group_id`, `kind`): totals, head to head against "me", per game, per player, activity and a per-group summary (`groups[]`). `group_id` limits every figure to that play group (404 for a group that is not yours). `kind` limits every figure to the plays of games of that kind (422 for an unknown kind). See [games-stats.md](games-stats.md).

### Play groups

| Endpoint | Notes |
|---|---|
| `GET /api/games/groups` | `archived` (`exclude` default, `include`, `only`). Items by name: `id, name, colour, archived, created_at, play_count` |
| `POST /api/games/groups` | `{name, colour?}`. `name` 1 to 64 characters, not blank; `colour` `#rrggbb`; **409** if the name exists ignoring case |
| `PATCH /api/games/groups/{id}` | `name` (409 on a duplicate), `colour` (`null` clears), `archived`. Plays keep their group |
| `DELETE /api/games/groups/{id}` | 204. Its plays are kept and become untagged (`group_id` is `null`). 404 for another user's group |

Plays: `POST /api/games/plays` and `PATCH /api/games/plays/{id}` accept `group_id` (a group of the user, or `null` to untag on PATCH; omitted stays). On POST an omitted `group_id` is inferred from the players (see [Player tags and inference](#player-tags-and-inference)); an explicit `null` means no group. A foreign or unknown group is a **422** (`group_not_found`). `GET /api/games/plays` accepts `group_id` (404 for another user's group). Every play carries `group_id` and `group_name` (both `null` when untagged).

### Players

| Endpoint | Notes |
|---|---|
| `GET /api/games/players` | `archived` as above. "Me" comes first (created on first use), then by name. Items: `id, name, colour, archived, is_me, created_at, play_count, group_id, group_name` (both `null` when untagged). Head-to-head records are in the [statistics](games-stats.md) |
| `POST /api/games/players` | `{name, colour?, group_id?}`; **409** if the name exists ignoring case; a foreign or unknown `group_id` is **422** (`group_not_found`) |
| `PATCH /api/games/players/{id}` | `name` (case-insensitive uniqueness, 409), `colour` (`null` clears), `group_id` (`null` clears; omitted stays), `archived`. "Me" cannot be archived (409) |
| `DELETE /api/games/players/{id}` | 204; **409** for "me" or a player with results (archive instead) |
| `POST /api/games/players/{id}/merge` | `{into_id}`: results of this player move to `into_id` and this player is deleted. Answers `{player, moved_results, combined_results}` |

Merging when a play holds both players: their two results become one on the target (no 409):
winner if either won, the better (lower) rank, the target's score and team with the source's
filling gaps. "Me" can be the target but never the merged-away player (409); merging a player
into itself is 422.

#### Player tags and inference

A player can carry one group tag (`player.group_id`), set on create or by PATCH. Only the user's own
groups are accepted, and archived groups are allowed (the same rule as for plays). Deleting a group
clears the tag of its players and keeps their plays.

A new play with no `group_id` in its body is given the group its players share, by
`infer_play_group(players)` (pure, `lumtracker/games/service.py`):

- every player carries the same non-null tag: the play gets that group;
- otherwise (a player untagged, tags that differ, or no players) the play gets no group.

An archived group still counts as the tag: archiving hides a group, it does not untag its players.
Sending `"group_id": null` explicitly means no group, even if inference would give one; sending a
group id uses that group. Editing a play (PATCH) never re-infers; it only applies the values sent.
Changing a player's tag does not change the groups of existing plays. Merging players does not
move tags.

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
| `/games/library` | Games grid: search, sort (name, last played, most played, year), kind filter (`?kind=`), archived toggle, pagination (24), kind badge, play count, last played, my wins; *Add game* |
| `/games/:id` | Kind badge, details, BGG link, play history, Log a play (game preselected), edit, archive/unarchive, refresh from BGG, delete (disabled with an explanation once the game has plays) |
| `/games/players` | "Me" first; add (optionally with a group), rename, colour, group picker (None or an active group, shown with its swatch and name), archive/unarchive, merge dialog, delete (only without plays). "Me" has no archive, merge or delete controls. Below them, the *Groups* section: add, rename, colour, archive and delete play groups (delete says that the plays are kept). Help text states the rule: a play gets a group when all its players share one tag |
| `/games/stats` | [My stats](#game-stats-page): your totals and record, head to head, groups, activity |
| `/games/stats/games` | [Game stats](#game-stats-page): per game, who beats whom, ratings |
| `/games/stats/players` | [Player stats list](#game-stats-page): every player's figures, each name opens their page |
| `/games/results` | Redirects to `/games/stats` (the win-loss summary now lives on My stats) |
| `/games/players/:id/stats` | [Player stats page](#player-stats-page): one player's record, per game and versus you |
| `/games/plays/new`, `/games/plays/:id/edit` | The play form (`?game=` and `?player=` preselect). A *Group* select. A new play whose players all share one group tag starts in that group, with the note *Group inferred from the players: <name>. Change or clear it.*; the inference follows the players until the select is changed. Otherwise a new play starts in the group of the last play saved in this browser (when that group is not archived), and none by default. The form always sends `group_id`: the group shown, or `null` when cleared, so the server does not infer again. Editing starts with the stored group |

### Game stats page

The stats pages are under `/games/stats`, one tab each (see [games-stats.md](games-stats.md#pages)). The
nav entry *Stats* opens **My stats** (`features/games/GamesStatsPage.tsx`, under *More* on mobile). The
tab bar (`StatsFrame.tsx`) goes to **Game stats** (`GameStatsPage.tsx`) and **Player stats**
(`PlayerStatsListPage.tsx`). Every page reads the same `GET /api/games/stats` with `include_archived=true`.
Filters live in the URL: `?year=` (Period, the API's `available_years` plus *All time*), `?kind=` (Kind,
*All kinds* by default; the Game picker then lists only games of that kind), `?group=` (Group, the active
play groups and *All groups* by default; an archived group is listed only when the URL selects it) and
`?game=`. *Clear filters* resets them.

My stats: overview cards (plays, hours as `3h 15m`, my W-L-D with the win rate or a dash, cooperative
record, most played game, undecided plays with an explanation); **Head to head** (one row per opponent:
plays together, me - them - draws with "neither" in a tooltip, my and their win rate, a two-sided rate bar
with text alternative, signed current streak and best streaks, cooperative record kept apart, last played;
sortable, a row expands to the per-game split; a *Player stats* link opens that opponent's player page with
the filters carried over); **Groups** (hidden while a group is selected; a group name sets `?group=`);
**Activity** (plays per month with a year, per year otherwise, most played games, frequent opponents). With
no plays the page invites you to log the first one; without a "me" player it says so and hides the personal
figures. Game stats: **By game** (sortable, a game name sets `?game=`), **Who beats whom** and **Ratings**.
Player stats: one row per player, sortable; in mobile mode the tables become stacked cards with a *Sort by*
select and 2.75rem controls.

An old `/games/stats?player=ID` link (the former opponent filter) redirects to
`/games/players/ID/stats`, keeping the other filters.

### Player stats page

`/games/players/:id/stats` (`features/games/PlayerStatsPage.tsx`) shows the same `GET /api/games/stats`
with `player_id=:id`: only the plays that player took part in. The filters are the game page's
(`?year=`, `?group=`, `?kind=`, `?game=`) and stay in the URL; a *Clear filters* keeps the player.
A *Game stats* link at the top goes back with the same filters, and the game page's links to a player
carry them the other way. The page has:

- overview cards for that player: plays, record (wins-losses-draws with the win rate), hours of their
  plays, average rank and score, the cooperative record and undecided plays;
- **Head to head versus me** (not on your own page): the head-to-head row between you and them, with
  the same columns and definitions as the game stats page;
- **by game**: one row per game the player played in: plays, their wins and win rate (competitive
  plays only), your wins and draws against them, and the last play. A game name sets `?game=`.

The per-game row comes from the game's `opponents` list, which the API keeps to the top five by
wins. A player outside that list in a game with more than five other players shows a dash for
wins and win rate in that game (the plays count is still right). Your own page reads your wins
from the game rows instead.

Players are linked to these pages from the Players page (*Stats*), the head-to-head opponent links, and
the player names in each play of a play list. A player id that is not a number goes back to the game stats.

*Add game* offers a BoardGameGeek search (results flag expansions and "Already added"), a Steam
search (*Search Steam*, results flag "Already added") and a manual form. A 503 from BGG (no token, token rejected) shows the server's message and a button to the
manual form. "Powered by BoardGameGeek" with a link is shown in the BGG search, on games with a
`bgg_id` and on the games list when it shows such a game. Steam data carries the Steam store credit
(*Data from the Steam store*, see [providers/steam.md](providers/steam.md#terms-and-attribution)) in
the Steam search, on games with a `steam_app_id` (with *View on Steam* and *Refresh from Steam*)
and on the games list when it shows such a game (required by BGG's terms, see
[providers/bgg.md](providers/bgg.md)).

The manual form (add and edit) has a *Kind* select, *Board game* by default. The play form's game
select shows each game's kind after its name (for example *Doom (2015) - Computer game*).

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

The JSON backup (`GET /api/export`, `POST /api/import/backup`) includes games (with their kind), players,
play groups, plays and results in its `games` section (backup version 4; version 3 files restore every
game as a board game unless it already exists, and version 2 files restore with no groups);
restoring matches games by BGG id or name, players and play groups by name and plays by game, time
and players. See
[import-export.md](import-export.md#native-backup).
