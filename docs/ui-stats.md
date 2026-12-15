# Stats UI

This page describes the Watch and Read stats. The Games module has its own page at `/games/stats`
(head to head, per game and per player, see [games.md](games.md#stats-page)); it reuses the chart
components in `charts.tsx` and the `formatMinutes` formatter (hours are converted to minutes).

Page `/stats` (`src/pages/StatsPage.tsx`, feature code in `src/features/stats/`), backed by
`GET /api/stats` ([stats.md](stats.md)).

* A **Period** select (All time or a year with activity) is stored in the URL as `?year=`.
  Choosing a year also shows the **recap** panel (plain sentences).
* A **media type** chip strip (All plus every type with entries in the period, from
  `MEDIA_TYPES`) is stored as `?type=` and combines with the period. *All* adds a *By category*
  table (entries, units, time watched, mean score per type; the type name opens that tab). A type
  tab shows the same charts for that type only and hides irrelevant figures: no time watched or
  episodes for manga, no chapters for anime, movies and series, no media-types chart.
* Watch time is formatted as `3d 4h 12m` (`formatMinutes`).
* Tiles: library entries, time watched, episodes and films, chapters, mean score.
* Charts (`charts.tsx`, plain SVG/HTML, no chart library): units per month/year and the score
  distribution as columns; status, media types, genres, studios and authors as horizontal bars.
* Accessibility and visual conventions: every chart has an `aria-label` summarising its values
  and a "Show data as table" disclosure with the same numbers; values are also printed on the
  marks, so colour never carries information. Marks use a single colour-blind-safe blue
  (Okabe-Ito `#0072B2`, lighter `#56B4E9` in dark mode).
* An empty library (or a year with nothing tracked) shows an explanatory message instead of
  charts; a chart with no data says so.
