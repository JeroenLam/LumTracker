# Games statistics

`GET /api/games/stats` returns win/loss statistics for the signed-in user's board game plays,
centred on the application user (the "me" player, see [games.md](games.md#the-me-player)).
Code: `lumtracker/games/stats.py` (logic) and `stats_schemas.py` (response). Other users' data is
never included. One query loads the (play, result) rows; the figures are computed in Python, so
the number of SQL statements does not grow with the history.

The UI is described in [games.md](games.md#game-stats-page) (game stats) and [games.md](games.md#player-stats-page) (one player, `player_id`).

## Query

| Parameter | Meaning |
|---|---|
| `year` | Calendar year (UTC, 1900-2200). Omit for all time |
| `game_id` | Only plays of this game (404 if it is not yours) |
| `player_id` | Only plays this player took part in (404 if not yours). The head-to-head list narrows to that opponent; with the "me" player it keeps everyone |
| `include_archived` | Default `true` (history is complete). `false` drops plays of archived games and hides archived players from `players`, `head_to_head`, `opponents`, `frequent_opponents` and `totals.players` (their plays still count in the other figures) |
| `group_id` | Only plays of this play group (404 if it is not yours). Omit for all plays (the all-groups view). See [play groups](#play-groups) |
| `kind` | Only plays of games of this kind: `board`, `video`, `web` or `other` (422 for any other value). Omit for all kinds. See [game kinds](games.md#kinds) |

All filters apply to every section, `group_id` and `kind` included. `available_years` ignores `year` (so a year
picker keeps all its options) but respects the other filters. `filters` echoes every filter that was
given, `kind` included (`null` when not given).

### Kind filter

`kind` keeps the plays of the games of that kind and drops every other play before any figure is
computed, so the definitions above are unchanged. Plays of a kind are counted by the kind of their
game *now*: changing a game's kind moves its history to the new kind. Every section takes the filter,
the groups summary too (its counts are the plays of that kind in each group). Example: with
`kind=web`, `totals.plays` is the number of web-game plays, `totals.my_wins` the web-game wins, and
`by_game` lists only web games.

## Definitions

A play is **competitive** (`cooperative = false`) or **cooperative**. Winners are the stored
`is_winner` flags ([games.md](games.md#who-won)). Outcome of a play for one participant:

| Outcome | Competitive play |
|---|---|
| **win** | someone won, the participant is a winner and not everyone is |
| **draw** | at least two participants and **all** of them are winners (everyone tied) |
| **loss** | someone won and the participant is not a winner |
| **undecided** | nobody is a winner (for example an unfinished game); counts as played, but is neither win, loss nor draw |

A single participant who wins is a win (a draw needs two or more). In a **cooperative** play all
results share one outcome: **won** when the flags are true, **lost** otherwise. Cooperative plays
are never part of a win rate.

- **Win rate** = wins / (wins + losses + draws), i.e. decided competitive plays the player took
  part in; draws count as not won. `null` when there is no such play. Rounded to 4 decimals.
- **Hours played** = sum of `duration_minutes` of the plays that have one, divided by 60 (2
  decimals); `plays_with_duration` says how many did.

### Head to head (against each other player)

For each non-me player that shared at least one play with me (in the filtered set):

- `plays_together`: all plays both took part in. They split into competitive plays
  (`competitive_plays`) and cooperative plays (`cooperative_plays` = `cooperative_won` +
  `cooperative_lost`).
- Competitive plays together: **my_wins** (I won, they did not), **their_wins** (they won, I did
  not), **draws** (both won, including a tie of everyone), **neither** (someone else won, both
  lost), **undecided** (nobody won). `decided_plays` = my_wins + their_wins + draws + neither.
- `my_win_rate` = my_wins / decided_plays, `their_win_rate` = their_wins / decided_plays (`null`
  when 0). Draws and "neither" lower both.
- **Streaks** run over the competitive plays together that have a winner, in order of `played_at`
  (then id). My win (they did not win) extends or starts my streak, their win theirs; a draw or a
  "neither" play ends any streak; undecided and cooperative plays are skipped (they neither extend
  nor break it). `current_streak` is signed: `+n` = I won the last n in a row, `-n` = they did,
  `0` = the last decided play was a draw / "neither" or there is none. `best_streak_me` and
  `best_streak_them` are the longest runs.
- `games`: the same split per game (`plays_together`, `my_wins`, `their_wins`, `draws`, `neither`,
  `undecided`, both win rates, `cooperative_won` / `cooperative_lost`), ordered by plays together;
  it adds up to the totals above and drives the expanded row of the stats page.
- `last_played_at`: latest play together. Sorted by `plays_together` desc, then name.

### Other sections

- `totals`: `plays`, `games` and `players` (distinct, "me" included), hours, then `my_*`: plays
  with me, competitive plays, wins, losses, draws, undecided, win rate, and the cooperative
  `cooperative_plays` / `cooperative_won` / `cooperative_lost` (plays I took part in).
- `by_game` (all games with plays, `plays` desc then name): `plays`, my plays / wins / losses /
  draws / win rate, my cooperative record, `average_score` (mean of every recorded score in the
  game) and `my_average_score`, `opponents` (top 5 other players by wins, then plays: `wins`,
  `plays` and `win_rate` as above, in that game) and `last_played_at`.
- `players` (including me, `plays` desc then name): `plays`, `competitive_plays`, `wins`,
  `losses`, `draws`, `undecided`, `win_rate`, the cooperative record, `average_score` and
  `average_rank` (only results that have one).
- `activity`: `granularity` `month` with `year` (`periods` = the twelve `YYYY-MM`, zero-filled)
  or `year` without it (`YYYY` from the first to the last year with plays, zero-filled); plays
  per period. `most_played_games` and `frequent_opponents` (plays together, from the head to
  head), both top 10, and `available_years` (newest first).
- `has_me`: false until the "me" player exists (it is created on first use of the players API);
  all `my_*` figures are then zero and `head_to_head` is empty.

## Play groups

A play belongs to at most one group ([games.md](games.md#play-groups)). Without `group_id` the
figures cover all plays, including untagged ones. With `group_id` every figure above covers only
the plays of that group, and `filters.group_id` echoes it. A player who is in two groups has separate
head-to-head records in each, because only the plays of one group count there.

`groups` lists every play group of the user (archived ones too), most plays first then by name:

- `group_id`, `name`, `archived`
- `plays`: every play tagged with the group (cooperative and undecided ones included)
- `my_wins`, `my_losses`, `my_draws` and `my_win_rate`, with the same definitions as the totals above
  (a win rate is `null` when there is no decided play)

The summary applies the other filters (`year`, `game_id`, `player_id`, `include_archived`) but
ignores `group_id`, so the groups stay side by side while one of them is selected. Untagged plays
are not in `groups` (they only appear in the all-groups figures), so the groups add up to the
all-groups plays minus the untagged ones. No definition in this document changed for play groups.

## Sample size

A win rate can rest on a handful of plays, where one more game moves it a lot. The API still returns
the rate unchanged; the frontend marks it instead.

- **Threshold:** 5 decided plays. A rate based on fewer than 5 decided plays is *low sample*. The
  constant `LOW_SAMPLE_MIN_DECIDED` in `frontend/src/features/games/sampleSize.ts` is the only place it
  is defined. Exactly 5 is not marked. A rate with no decided play is a dash and is not marked either.
- **Decided plays** are the counts the API already returns: wins + losses + draws for a player's or
  game's record, and `decided_plays` for a head-to-head pair (the same denominator as the rate).
- **Marker:** the text `few plays`, with a dashed outline, after the rate. The rate itself is muted
  (grey text, and a faded bar in head to head). Colour is not the only cue.
- **Tooltip:** a "?" control next to the marker (`Why is this marked few plays?`) opens the explanation
  on hover, focus or tap: *"Based on N decided plays, fewer than 5. This win rate is not reliable yet and
  can change a lot with a few more plays. The figure itself is unchanged."*
- **Page note:** the game and player stats pages say once, under the overview, that rates on fewer than
  5 decided plays are muted and marked.
- **Sorting** uses the same rate as before, and low-sample rows are not hidden or moved.
- **Where:** the overview *My record* tile, the head-to-head table (both rates), the per-game table, the
  groups summary and the player page (overview record, per-game table, head to head versus you).
- **Not marked yet:** a player's win rate in one game on the player page when that player is not you.
  `by_game[].opponents[]` gives their wins and rate there but not their decided plays, so the frontend
  cannot count them. Marking those rows needs a `decided` count on `GameOpponent` (a backend change, not
  made for this).

The rate definitions above do not change; the marker is presentation only.

## Worked example

Me against Ann, in order: I win, she wins, tie (both win), Bob wins (we both lose), I win,
three-way tie (all win), I win, I win, plus one cooperative win and one cooperative loss.
Plays together 10; my_wins 4, their_wins 1, draws 2, neither 1, decided 8; my win rate 4/8 = 0.5,
hers 1/8 = 0.125; streaks: wins, loss, draw, neither, win, draw, win, win give current 2, best
mine 2, best hers 1. `tests/test_games_stats.py` seeds a 13-play history and checks every figure
against hand-computed values.
