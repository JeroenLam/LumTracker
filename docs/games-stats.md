# Games statistics

`GET /api/games/stats` returns win/loss statistics for the signed-in user's board game plays,
centred on the application user (the "me" player, see [games.md](games.md#the-me-player)).
Code: `lumtracker/games/stats.py` (logic) and `stats_schemas.py` (response). Other users' data is
never included. One query loads the (play, result) rows; the figures are computed in Python, so
the number of SQL statements does not grow with the history.

The UI is described in [games.md](games.md#game-stats-page) (game stats) and [games.md](games.md#player-stats-page) (one player, `player_id`).

## Pages

The statistics are split over pages under `/games/stats`. Every page has the same tab bar and filter bar
(`?year=`, `?game=`, `?group=`, `?kind=`); switching tab keeps the filters in the URL.

| Page | Route | Shows |
|---|---|---|
| My stats | `/games/stats` | Your totals and record (wins, losses, draws, win rate), head to head, groups, activity |
| Game stats | `/games/stats/games` | The figures per game (select a game to filter), who beats whom, ratings |
| Player stats | `/games/stats/players` | Every player in the filtered plays: plays, wins, losses, draws, win rate, average rank and score. A name opens `/games/players/:id/stats` |
| Overall | `/games/stats/overall` | Every player in the filtered plays: plays, wins, losses, draws, win rate, average finishing position out of 8 and favourite game. Column headers sort. Reads `GET /api/games/stats/overall` (see All players) |

`/games/results` (the former win-loss summary) redirects to My stats with its filters. An old
`/games/stats?player=ID` link redirects to that player's page.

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

## All players

`GET /api/games/stats/overall` gives one row per player for the all-players page: wins, losses,
draws, average finishing position and favourite game. Code: `lumtracker/games/overall_stats.py`
(logic) and `stats_schemas.py` (`OverallStatsOut`). It loads the plays once (`stats.load_plays`)
and reuses the outcome tally of `GET /api/games/stats` and the placement rule of
[Placement](#placement), so the number of statements does not grow with the number of players.

### Query

| Parameter | Meaning |
|---|---|
| `year` | Calendar year (UTC, 1900-2200). Omit for all time |
| `game_id` | Only plays of this game (404 if it is not yours) |
| `group_id` | Only plays of this play group (404 if it is not yours). Omit for all plays |
| `kind` | Only plays of games of this kind (422 for any other value). Omit for all kinds |
| `include_archived` | Include archived games and players (default `true`). `false` drops their plays and rows |

There is no `player_id`: every player with a play in the filter is listed. `filters` echoes the
parameters, with `player_id` always `null`. `has_me` says whether the user has a "me" player.

### Figures

Each row in `players` (one per player with at least one play in the filter):

- `player_id`, `name`, `is_me`, `archived`.
- `plays`: every play the player took part in, cooperative and undecided ones included.
- `wins`, `losses`, `draws` and `win_rate`: the same outcomes as `PlayerStats` in
  `GET /api/games/stats` (the same `Record` logic). `win_rate` is wins over decided plays and
  `null` when there is none.
- `average_position_8`: the mean position on an 8-player scale, 1.0 for first and 8.0 for last,
  rounded to 2 decimals. For each play with a known order (the placement rule, see
  [Placement](#placement)): `position8 = 1 + 7 * normalised`, where `normalised = (p - 1) / (n - 1)`,
  `p` the player's position and `n` the number of participants. Cooperative plays, solo plays and
  plays with no order are skipped, as in placement. The scale is fixed at 8 whatever the table size,
  so a 2-player win is also 1.0. `null` when no play is used.
- `favourite_game`: `{game_id, name, plays}` for the game the player has played most in the filter.
  Ties go to the name (case-insensitive), then the lower game id. `null` when there are no plays.

Rows are sorted by `plays` descending, then by name (case-insensitive), then by player id.

## Finishing comparisons

`GET /api/games/players/{player_id}/comparisons` says, for each other player, how often they
finished above or below `player_id` in the plays they shared. It backs the "Finishing against
you" section of My stats and the "Finishing against <player>" section of the player stats page.
Code: `lumtracker/games/comparison.py` and `comparison_schemas.py`.

- A play counts for another player when both have a position in it, from
  [Placement](#placement): the rank when every participant has one, else the score. Cooperative
  plays, solo plays and plays with no order are left out, and `skipped` counts them by reason.
- `plays_compared`: the shared plays where both have a position. It is the denominator of the rates.
- `higher`: the other player has the better position (a lower position number).
- `lower`: the other player has the worse position.
- `equal`: the same position (a tie). `higher + lower + equal = plays_compared`.
- `higher_rate` = `higher / plays_compared`, `lower_rate` = `lower / plays_compared`, each rounded
  to four decimals; `null` when there is no comparable play.
- Filters are those of placements: `year`, `game_id`, `group_id` and `kind`.
- Players with no comparable play are not listed. Rows sort by `plays_compared` (most first), then
  by name.

Worked example: me and Ann share four plays. Ann is ahead of me in two (rank 1 against my 2, and a
higher score than mine), behind in one (rank 2 against my 1), and level in one (both rank 1). Ann's
row: `plays_compared` 4, `higher` 2, `lower` 1, `equal` 1, `higher_rate` 0.5, `lower_rate` 0.25.

## Rivalries

`GET /api/games/rivalries` is the who-beats-whom matrix: for every pair of players, how often each one
placed above the other in the plays they both took part in. Code: `lumtracker/games/rivalries.py` (logic)
and `rivalries_schemas.py` (response). It has its own query (`stats.load_plays` plus one player query), so
the number of statements does not grow with the history. Unlike the stats above, it uses the **placement
order** of [Placement](#placement), not the stored winner flags. The UI is in [ui-stats.md](ui-stats.md#who-beats-whom).

### Query

| Parameter | Meaning |
|---|---|
| `year` | Calendar year (UTC, 1900-2200). Omit for all time |
| `game_id` | Only plays of this game (404 if it is not yours) |
| `group_id` | Only plays of this play group (404 if it is not yours). Omit for all plays |
| `kind` | Only plays of games of this kind (422 for any other value). Omit for all kinds |

There is no `include_archived` and no `player_id`: archived players are always listed (the history is
complete) and every player of the filtered plays is in the matrix.

### Definitions

- **Counted play:** a competitive play (`cooperative = false`) with at least two participants that passes
  the filters. Cooperative plays and solo plays are left out of everything here.
- **Decided pair:** a counted play with a placement order (`placement.order_positions`: rank, else score;
  tied participants share the average of the positions they cover). Within it, A **beats** B when A's
  position is better than B's, **ties** when the positions are equal, and loses when B's is better.
- **Undecided pair:** a counted play with no placement order (for example only the winner flag is recorded).
  It counts as played, but is neither a win, a loss nor a tie, as with the undecided plays elsewhere.
- For an ordered pair (A, B): `plays` = counted plays with both; `wins` = plays A placed above B;
  `losses` = plays B placed above A (so the cell for (B, A) has `wins` and `losses` swapped); `ties`;
  `undecided_plays`; `decided_plays` = `wins` + `losses` + `ties`, the denominator for the decided
  record, and `plays` = `decided_plays` + `undecided_plays`.
- **Players:** every player of a counted play, sorted by `plays` (counted plays they took part in) desc, then
  name, then id. Each has `decided_plays` too. Rows and columns of the matrix use this order.
- **Cells:** one per ordered pair of listed players (`n` players give `n * (n - 1)` cells, a pair that
  never met has zeros). The matrix is read *rows beat columns*: the cell (row, column) holds `wins` for the row
  player.
- **Totals:** `plays` (counted plays), `decided_plays` (with a placement order) and `undecided_plays`
  (without). These count plays, not pairs: a three-player play is one play and three pairs.
- **Closest rivalries** (`top_rivalries`): the unordered pairs with at least one counted play, the ten with the
  most plays first. Among equal plays, the closest record first: smaller `|wins - losses|`, then the order of
  `players`. The first player of each pair is the one listed earlier in `players`.

### The application user (the "me" player)

The matrix **includes the user** as an ordinary player, because the issue asks for every pair of players.
The "me" player is flagged `is_me` and the UI calls it "you". Nothing else treats the user differently: a
pair with the user is counted exactly like any other pair. The head-to-head list and the other stats keep
their "me against the others" view; the matrix is the only place where two other players are compared.

### Worked example

The history of `tests/test_games_rivalries.py` (players admin = me, Ann, Bob; Azul and Brass):

| Play | Game | Participants | Order | Counted |
|---|---|---|---|---|
| P1 Jan 1 | Azul | admin 1, Ann 2, Bob 3 (rank) | rank | yes |
| P2 Jan 2 | Azul | admin 10, Ann 10, Bob 5 (score) | score | yes |
| P3 Jan 3 | Azul | Ann 1, admin 2, Bob 2 (rank) | rank | yes |
| P4 Jan 4 | Brass | winner flags only | none | yes, undecided |
| P5 Jan 5 | Brass | three, cooperative | - | no |
| P6 Jan 6 | Azul | admin alone (solo) | - | no |
| P7 Feb 1 | Brass | Bob 1, Ann 2 (rank), no admin | rank | yes |
| P8 Jun 2025 | Azul | Bob 1, admin 2 (rank) | rank | yes |

Counted: 6 plays, 5 decided, 1 undecided. Pair by pair (`wins`-`losses`-`ties`, plays):
admin v Ann 1-1-1 (4 plays: P1 admin above, P2 tie, P3 Ann above, P4 undecided); admin v Bob 2-1-1
(5 plays: P1 and P2 admin above, P3 tie, P8 Bob above, P4 undecided); Ann v Bob 3-1-0 (5 plays: P1, P2, P3
Ann above, P7 Bob above, P4 undecided). Players: Bob 6 plays, admin 5, Ann 5. `top_rivalries`: Bob v admin
(margin 1), Bob v Ann (margin 2), admin v Ann (4 plays). With `year=2026` P8 drops out: admin v Bob
becomes 2-0-1 over 4 plays. With `game_id` of Brass only P4 and P7 count.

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
  groups summary, the player page (overview record, per-game table, head to head versus you) and the
  who-beats-whom matrix (each pair's decided plays, see [Rivalries](#rivalries)).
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

## Placement

`GET /api/games/players/{player_id}/placements` shows where one player (any player of the user,
the "me" player included) places in the plays they took part in, normalised for the number of
participants. Code: `lumtracker/games/placement.py` (logic) and `placement_schemas.py` (response).
It has its own query (one statement, the same loader as the stats page); the figures are computed
in Python, so the number of statements does not grow with the history. 404 for a player, game or
group that is not yours; 422 for an unknown `kind`.

Filters: `year`, `game_id`, `group_id` and `kind`, with the same validation and meaning as in
[Query](#query). `include_archived` does not apply here.

### Placement of one play

Only plays the player took part in are looked at; a play without the player is not counted at all.
In this order, the first rule that applies decides:

1. **cooperative**: the play is cooperative (`skipped.cooperative`), whatever its ranks or scores.
2. **solo**: fewer than two participants (`skipped.solo`).
3. **no order**: the order below does not exist (`skipped.no_order`).

Otherwise the play is used. The **order** is by rank (lower is better) when *every* participant has
a rank; else by score (higher is better) when *every* participant has a score; else there is no
order. A rank beats a score when both are recorded. Participants that are tied share the average of
the positions they cover: two tied for first are both 1.5, and three tied for first are all 2.

Each used play gives the player:

- **raw placement** `p`: the player's position (1 = first, possibly a half-integer for a tie).
- **normalised placement** `(p - 1) / (n - 1)` with `n` the number of participants (at least two):
  0 is first, 1 is last, 0.5 the middle. Computed exactly, rounded only in the response.

### Figures

- `plays`: used plays. `skipped`: the player's plays that were skipped, by reason (one reason per play).
- `histogram`: 10 equal bins over normalised placement, one count per used play. Bin `i` is
  `[i/10, (i+1)/10)` (`low`, `high`, `plays`); the last bin also includes 1. A placement exactly on a
  bin edge goes into the upper bin (0.5 is in the bin from 0.5 to 0.6).
- `average_normalised` (4 decimals), `average_raw` (2 decimals): means over the used plays.
- `players_average_raw`: the mean number of participants over the used plays (2 decimals), so
  `average_raw` can be read against the typical table size.
- `win_rate`: the stats-page definition ([Definitions](#definitions)) over **all** the player's plays
  in the filter, skipped ones included (a solo win counts, a cooperative play does not). 4 decimals.
- `by_player_count`: five entries in this order: exact 2, 3, 4, 5, then `6+` with `min_players` 6
  and `max_players` `null`. Each has `plays` (used plays with that many participants),
  `average_normalised`, `average_raw`, `win_rate` (over every play of that count, skipped ones
  included, cooperative plays left out as usual) and a `histogram` with 5 equal bins over [0, 1].
  A solo play is in no entry (its win counts only in the overall `win_rate`).
- `by_game`: one entry per game the player took part in (in the filter): `game_id`, `name`, `plays`
  (used plays of that game), `average_normalised` and `win_rate` (over every play of the game, as
  above). Sorted by `plays` desc, then name.

All averages are `null` when there is no used play (and the histogram is then all zeros). A
`win_rate` is `null` when the player has no decided play in its scope.

### Worked example

With me as the player, in 2026 (`tests/test_games_placement.py`, class `World`): 16 plays, of which
11 are used. Ranks and scores as in the tests:

| Play | Game | Participants | Order | My position | Normalised | Outcome |
|---|---|---|---|---|---|---|
| P1 | Azul | 3 | rank | 1 | 0 | win |
| P2 | Azul | 3 | rank, tie for 1st with Ann | 1.5 | 0.25 | win |
| P3 | Azul | 3 | score (Ann 20, me 10, Bob 5) | 2 | 0.5 | loss |
| P4 | Azul | 2 | score, tie 7-7 (both win) | 1.5 | 0.5 | draw |
| P5 | Azul | 2 | rank (Ann 1, me 2) | 2 | 1 | loss |
| P6 | Azul | 2 | rank | 1 | 0 | win |
| P7 | Brass | 4 | score | 1 | 0 | win |
| P8 | Brass | 4 | rank (me 3) | 3 | 2/3 | loss |
| P9 | Azul | 5 | all rank 1 (all win) | 3 | 0.5 | draw |
| P10 | Azul | 6 | rank (me 6) | 6 | 1 | loss |
| P11 | Azul | 7 | score (me highest) | 1 | 0 | win |
| P12 | Azul | 1 (solo) | - | - | skipped: solo | win |
| P13 | Azul | 3, cooperative | - | - | skipped: cooperative | won |
| P14 | Azul | 3 | none (only the winner flag) | - | skipped: no order | win |
| P15 | Brass | 2 | none | - | skipped: no order | loss |

Results: `plays` 11; `skipped` no_order 2, cooperative 1, solo 1. Normalised values sum to 53/12,
so `average_normalised` = 53/132 = 0.4015. Raw placements sum to 23, `average_raw` = 2.09;
`players_average_raw` = 41/11 = 3.73. `histogram` = 4, 0, 1, 0, 0, 3, 1, 0, 0, 2 (the
4 plays at 0, the 2 at 1 in the last bin). `win_rate` = 7 wins / (7 + 5 losses + 2 draws)
= 0.5. `by_player_count`: 2 players (P4, P5, P6, plus P15 in the rate) 0.5 and rate 0.25;
3 players (P1, P2, P3, plus P14) 0.25 and 0.75; 4 players (P7, P8) 0.3333 and 0.5;
5 players (P9) 0.5 and 0.0; 6+ (P10, P11) 0.5 and 0.5. `by_game`: Azul 9 plays, 0.4167, 6 / 11 =
0.5455; Brass 2 plays, 0.3333, 1 / 3 = 0.3333.
With `group_id` of a group holding P1 to P6 only: `plays` 6, `average_normalised` 0.375, `win_rate` 0.5.

The player stats page shows these figures (histogram, count view, per-game table); see
[ui-stats.md](ui-stats.md#player-placement).

## Rating

`GET /api/games/ratings` gives each player an Elo skill rating, so the table can show who is better rather
than who has the best raw record. Code: `lumtracker/games/rating.py` (pure functions: `expected_score`,
`play_changes`, `replay`, `downsample`), `rating_service.py` (selects the plays, builds the response) and
`rating_schemas.py`. The plays come from the same loader as the stats page (one statement); with the games and
players lookups the statement count does not grow with the history (tested).

### Constants

| Constant | Value | Meaning |
|---|---|---|
| `START_RATING` | 1500 | Rating of every player at the start of each replay |
| `K_FACTOR` | 32 | Scale of one rating change |
| `HISTORY_MAX_POINTS` | 200 | Most history points per player (longer histories are downsampled) |

The response repeats them in `constants`. A two-player play between equal players moves each side by K/2 = 16.

### Which plays are rated

The same rules as [Placement](#placement). A play is **skipped** (counted in `skipped`, one reason per play) when
it is cooperative (`cooperative`), when it has fewer than two participants (`solo`), or when there is no order
(`no_order`: not every participant has a rank, nor every participant a score). Every other play is rated, whether
or not someone is marked as a winner. The winner flags are not used for ratings: the placement is.

### Update

Plays are replayed in `played_at` order, then `id` (the same order as the other statistics). For a rated play
with participants `i` and `j` (`n` participants in all), the score of `i` against `j` is 1 if `i` is placed higher,
0.5 if they tie and 0 otherwise. The expected score is `E_ij = 1 / (1 + 10^((R_j - R_i) / 400))` with the
ratings `R` from **before** the play. Each participant changes by

`delta_i = K * (sum over j != i of (S_ij - E_ij)) / (n - 1)`

So with two players this is the usual Elo update, and with more players the change is the mean over the opponents
(a play moves the same total however many players it has). All changes of a play are computed before any rating
moves. The changes of a play always add up to zero.

### Draws and ties

A tie in position scores 0.5 for that pair. Two equal players tied: nothing moves. A tie
for first among three players (two share 1.5): the two tied players gain against the one placed last and do not
move against each other. Ratings are kept as exact numbers while replaying and rounded to one decimal in the response.

### Scope and output

- `year`, `group_id`, `game_id` and `kind` choose the plays that are replayed. Every replay starts at `START_RATING`,
  so a year's ratings do not carry over from the previous year, and a filtered view is a rating of those plays only.
- `player_id` narrows the output to that player (their row and history). It does not change the ratings, which
  always use every play of the other filters, because a player's rating depends on their opponents. It is 404 for
  a player that is not yours.
- `players`: everyone in the filtered plays (and `player_id`), rated players first, highest rating first. A player
  with no rated play has `rating`, `rating_change` and history `null` or empty and `rated_plays` 0; the UI shows a dash.
- `rating_change` is the rating minus `START_RATING` (one decimal). `rated_plays` is the number of rated plays the
  player took part in.
- `history`: one point per rated play, oldest first: the rating after the play and the change in it. When there are
  more than `HISTORY_MAX_POINTS`, points are taken evenly spaced (first and last kept), and `history_sampled` is true;
  `history_total` is the full count.
- `by_game`: each game with rated plays is replayed on its own, so a game's ratings are separate from the overall
  ones. Players with a rated play in that game are listed, highest first; games with the most rated plays come first.
- `plays_used` and `skipped` count the plays of the filter, before the `player_id` narrowing.

### Sample size

A rating on fewer than 5 rated plays (`LOW_RATING_MIN_PLAYS`, `frontend/src/features/games/sampleSize.ts`) is marked
*few plays*, as a win rate is: a rating moves most in its first plays. The rating is still returned and shown.

### Worked example

Three players, A, B and C, start at 1500 and are placed 1st, 2nd and 3rd in one play. Every pair is decided, so
A's pairwise scores against B and C are 1 and 1 against expected 0.5 each: `delta_A = 32 * (0.5 + 0.5) / 2 = +16`.
B wins against C and loses to A: `delta_B = 32 * (-0.5 + 0.5) / 2 = 0`. C loses both: `delta_C = -16`. Result:
A 1516.0, B 1500.0, C 1484.0.

Then two players, 1516 (A) and 1484 (B), play again and A loses. `E_A = 1 / (1 + 10^(-32/400)) = 0.5459`, so
A moves by `32 * (0 - 0.5459) = -17.4695` (1498.5305, shown 1498.5) and B by `+17.4695` (1501.4695, shown 1501.5).

`tests/test_games_rating.py` checks these values by hand, plus a tie for first, the zero-sum property, the order of
plays with the same `played_at`, solo, cooperative and no-order skips, the filters and the query count.
