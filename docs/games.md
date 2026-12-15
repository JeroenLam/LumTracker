# Games (board games)

Board games are **not** `Media`. They have their own tables, all per user (see
[modules.md](modules.md) and [architecture.md](architecture.md#modules)). This page describes the
data model and the rules for plays. There is no API or UI yet; they come in later issues of the
modules epic.

Code: models in `lumtracker/models/games.py`, rules in `lumtracker/games/service.py`, migration
`0017_games`.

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

## Future work

The JSON backup (`GET /api/export`, see [import-export.md](import-export.md)) does not include
games, players or plays yet. The backup is versioned, so adding them is a follow-up change that
bumps its version.
