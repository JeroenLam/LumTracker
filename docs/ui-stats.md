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
