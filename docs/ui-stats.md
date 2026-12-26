# Stats UI

This page describes the Watch and Read stats. The Games module has two stats pages of its own, the game
stats page at `/games/stats` (overview, per game, activity, head to head) and the player stats page at
`/games/players/:id/stats` (one player's record, per game and versus you). See
[games.md](games.md#game-stats-page) and [games.md](games.md#player-stats-page). They reuse the chart
components in `charts.tsx` and the `formatMinutes` formatter (hours are converted to minutes).

Pages `/watch/stats` and `/read/stats` (`src/pages/StatsPage.tsx`, feature code in `src/features/stats/`), backed by
`GET /api/stats` ([stats.md](stats.md)).

* A **Period** select (All time or a year with activity) is stored in the URL as `?year=`.
  Choosing a year also shows the **recap** panel (plain sentences).
* A **media type** chip strip (All plus every type with entries in the period, from
  `MEDIA_TYPES`) is stored as `?type=` and combines with the period. *All* adds a *By category*
  table (entries, units, time watched, mean score per type; the type name opens that tab). A type
  tab shows the same charts for that type only and hides irrelevant figures: no time watched or
  episodes for manga, no chapters for anime, movies and series, no media-types chart.
* **Books** (Read module): the All tab adds the *Books finished* tile next to *Pages read* (once the
  library has a book). The *Books* tab replaces the generic activity, score and genre, studio and
  author charts with book ones, all over the finished books: books finished per month (with a
  year) or per year (all time), pages read per period, a rating distribution with the mean, top
  authors and top genres, the longest and shortest finished book and the average page count, and
  a *Reading now* list (page reached, pages left, a progress bar when the length is known; a book
  without a page count says so). The recap of a year has book sentences too. Books have no time
  watched, episodes or minutes anywhere.
* Watch time is formatted as `3d 4h 12m` (`formatMinutes`).
* Tiles: library entries, time watched, episodes and films, chapters, pages read, books finished,
  mean score (only the ones that apply; the grid adapts to their number). The book tab adds the
  longest, shortest and average page count as cards whose titles truncate on small screens.
* Charts (`charts.tsx`, plain SVG/HTML, no chart library): units per month/year and the score
  distribution as columns; status, media types, genres, studios and authors as horizontal bars.
* Accessibility and visual conventions: every chart has an `aria-label` summarising its values
  and a "Show data as table" disclosure with the same numbers; values are also printed on the
  marks, so colour never carries information. Marks use a single colour-blind-safe blue
  (Okabe-Ito `#0072B2`, lighter `#56B4E9` in dark mode).
* An empty library (or a year with nothing tracked) shows an explanatory message instead of
  charts; a chart with no data says so.

## Win-loss results

`/games/results` (linked as *Win-loss summary* from the game stats page) shows only the figures a
player asks for most: wins, losses, draws and win rates. It takes the same filters as the game stats
page (year, game, group and kind, in the URL), read from the same `GET /api/games/stats` response.

- An overview of your wins, losses, draws and overall win rate.
- *By game*: your wins, losses, draws and win rate in each game.
- *Against each player*: your wins, their wins, draws and your win rate against each opponent.

Nothing else is shown (no hours, activity, rivalries or ratings). Win rates on fewer than 5 decided
plays are marked "few plays", as on the other pages, and undecided plays stay out of every figure.

## Games stats UI

Win rates on fewer than 5 decided plays are muted and marked with the text *few plays*, with a tooltip
that the rate is not reliable yet. The threshold is one constant in `features/games/sampleSize.ts`; the
rules and the wording are in [games-stats.md](games-stats.md#sample-size). The marker shows in the overview
record, the head-to-head table (both rates and the bar), the per-game and groups tables and the player page.
Sorting is unchanged and no row is hidden.

Both pages keep their filters in the URL (`?year=`, `?group=`, `?kind=`, `?game=`) and share the
filter bar (`features/games/statsParts.tsx`, URL helpers in `statsQuery.ts`). The player page adds
`player_id` from the path, and the filters carry between the two pages (a link from the game page to a
player keeps the period, group, kind and game; the player page links back with the same). The old
`?player=` on the game page redirects to the player page. Tables are the shared `DataTable`, which
turns into stacked cards on phones; charts are the Watch and Read ones above.

### Who beats whom

The game stats page has a *Who beats whom* section after the head-to-head table, from
`GET /api/games/rivalries` (definitions in [games-stats.md](games-stats.md#rivalries)). It takes the period,
group, kind and game filters of the page and is requested separately, so an error there leaves the rest of the
page in place.

- **Matrix:** a table, rows beat columns. Each cell reads `wins-losses` and, under it, the ties when there are
  any. The diagonal is a dash ("Same player"). A cell with no decided play reads a dash. The application user is
  labelled "(you)" in the headers and in the text.
- **Colour:** the background is blue when the row player placed above more often, orange when less often, and
  darker for a clear lead (3 in 4 decided plays or more, or 1 in 4 or fewer). The numbers carry the same
  information, so colour is not the only cue. The page text explains the reading.
- **Detail:** each cell has its full reading as a hover title and as screen reader text: plays placed above in
  each direction, ties, undecided plays and the plays together.
- **Few plays:** a pair with fewer than 5 decided plays is muted and marked *few plays* with the same explanation
  as the win rates (`LowSample`, threshold `LOW_SAMPLE_MIN_DECIDED`).
- **Closest rivalries:** a list under the matrix, the most-played pairs with the closest record first, as text
  (for example "5 plays together: Bob placed above admin (you) 1 times, admin (you) above Bob 2 times, 1 tied").
  It is also the list view on a phone; the matrix itself scrolls sideways when it is wider than the screen.
- **Where:** `features/games/RivalryMatrix.tsx` (components), `rivalryFormat.ts` (labels, tone and cell text),
  `statsApi.ts` (`useRivalries`). The matrix is not shown on the player page.

### Player placement

The player page has a *Where they place* section below the overview, from `GET /api/games/players/{id}/placements`
(definitions in [games-stats.md](games-stats.md#placement)). It takes the same filters as the page (period, group,
kind, game) and is requested separately, so an error there does not hide the rest of the page.

- **Summary:** plays with a placement, with the skipped plays by reason (no order, cooperative, solo) in words; the
  average normalised placement (0 = first, 1 = last) with a scale; the average raw position with the average number
  of players.
- **Histogram:** 10 bins of normalised placement, empty bins included. Each bar prints its count, and the chart's
  text alternative lists every bin as `0.0–0.1: 2`, so the values do not depend on colour.
- **By player count:** cards for 2, 3, 4, 5 and 6+ players, each with the plays, the average and the average position,
  the win rate and a small 5-bin histogram (its values are in the text alternative). An empty count says so.
- **By game:** a sortable table (plays with a placement, average placement, win rate). Selecting a game sets the game
  filter, as in the per-game table above it.

A placement average on fewer than 3 used plays (`LOW_PLACEMENT_MIN_PLAYS` in `features/games/sampleSize.ts`) is
marked *few plays* with a tooltip; the figure is unchanged. This is a count of plays, not decided plays, so it is a
separate threshold from the win-rate one. The per-count and per-game win rates are shown without that marker because
the API does not return their decided plays. If no play has an order, the section says so and gives the reasons.
On phones the per-game table becomes stacked cards, as the other tables do.

### Ratings

The game stats page has a *Ratings* section (after *Groups*, before *By game*) from `GET /api/games/ratings`, with the page's
filters. It is a leaderboard of everyone in the filtered plays: rating, change over the period (the rating minus
1500), and the number of rated plays. Rated players come first, highest first; an unrated player shows a dash.
Ratings on fewer than 5 rated plays are muted and marked *few plays*, as win rates are. Its definitions are in
[games-stats.md](games-stats.md#rating).

The player page has a *Rating* section below *Where they place*. It shows the current rating (with the same marker),
the change over the period and the rated plays, and a line chart of the rating after each rated play, with the play
dates at its ends. The chart is an SVG drawing with an accessible summary (the count, the first and last rating, the
lowest and the highest), and a *Show data as table* disclosure lists every point. When the history is downsampled
the section says how many points it shows. A player with no rated play sees why.
