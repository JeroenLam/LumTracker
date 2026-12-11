# Stats UI

Page `/stats` (`src/pages/StatsPage.tsx`, feature code in `src/features/stats/`), backed by
`GET /api/stats` ([stats.md](stats.md)).

* A **Period** select (All time or a year with activity) is stored in the URL as `?year=`.
  Choosing a year also shows the **recap** panel (plain sentences).
* Tiles: library entries, time watched, episodes and films, chapters, mean score.
* Charts (`charts.tsx`, plain SVG/HTML, no chart library): units per month/year and the score
  distribution as columns; status, media types, genres, studios and authors as horizontal bars.
* Accessibility and visual conventions: every chart has an `aria-label` summarising its values
  and a "Show data as table" disclosure with the same numbers; values are also printed on the
  marks, so colour never carries information. Marks use a single colour-blind-safe blue
  (Okabe-Ito `#0072B2`, lighter `#56B4E9` in dark mode).
* An empty library (or a year with nothing tracked) shows an explanatory message instead of
  charts; a chart with no data says so.
