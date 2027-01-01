# Wrapped

Wrapped is a yearly summary of what you consumed, per category and per month (similar to the
MyAnimeList year review). It is built from a monthly activity record that LumTracker keeps for
each user (issue #119).

## Categories and units

Each category counts one unit of consumption, as the UI shows it:

| Category | Unit | Counted from |
| --- | --- | --- |
| `anime` | episodes | anime entries |
| `series` | episodes | series entries |
| `movie` | movies | movie entries |
| `manga` | chapters | manga entries |
| `book` | pages | book entries |
| `game` | plays | board and other games (the Games module) |

Volume progress is not counted. It has its own counter on the entry.

## What counts

A change counts when it adds consumption. A decrease never subtracts: the figure is how much was
consumed in a month, not the current state.

- **Library progress.** When you raise an entry's progress (by editing it, or by adding an entry
  with progress above zero), the rise is counted: `new - old`. Lowering the progress counts nothing.
- **Marking units.** When you mark episodes or chapters as consumed, each newly marked unit counts
  once. Marking a unit that is already marked counts nothing, and unmarking counts nothing. The
  progress change that follows from the marks is not counted a second time. Volumes are not counted.
- **Movies.** A movie counts once, whether you set its progress to 1 or mark its unit.
- **Game plays.** Logging a play (`POST /api/games/plays`) counts one game. Editing a play does not
  count again, and deleting a play does not subtract.
- **Imports do not count.** MyAnimeList, AniList, Goodreads, StoryGraph and BoardGameGeek imports,
  and a JSON backup restore, write historical data, so they record nothing. Progress that comes
  from a media server (Jellyfin, Plex) is consumption as it happens, so it is counted like a
  manual mark.

## Months

Every change is filed under the **current UTC month**, the month of the time it was made. A
change made near a month boundary can therefore show in the neighbouring month for your local
time zone. A game play is filed under the UTC month of its `played_at` time.

## Backfill

When the feature was added, existing history was copied into the monthly record, so a Wrapped for
the past year is not empty:

- dated unit progress (each consumed episode, chapter or movie), by the UTC month it was marked;
- game plays, by the UTC month of `played_at`.

Not backfilled:

- counter-only progress: books, and anime or manga whose progress was set without unit records.
  These have no dates, so they are not placed in a month. Their past consumption does not appear
  in Wrapped.
- volumes.

## API

`GET /api/wrapped?year=YYYY` (signed in, for the current user):

- `year`: the year to show. Defaults to the current UTC year.
- `years`: the years that have any recorded activity, newest first.
- `categories`: one item per category, in the order of the table above. Categories with no
  activity in the year are still listed, with zeros, so the layout is stable. Each item has:
  - `category`;
  - `total`: the sum for the year;
  - `months`: twelve integers, January first, zeros included;
  - `busiest_month`: 1 to 12 for the month with the most (the earliest on a tie), or `null` when
    `total` is 0.

A year outside 1970 to 9999 is rejected with 422. Another user's activity is never included.
The response models are in the OpenAPI document (`frontend/openapi.json`).

## In the app

The Wrapped page is at `/wrapped`, and is linked from the Home page and the main navigation.

- The year is in the URL (`/wrapped?year=2026`), so a link to a past year works. The year select
  lists only the years the API returns. Without a year, or with one that has no activity, the page
  moves to the newest year with activity.
- The highlights show the total across categories, how many categories have activity, and the
  busiest month across categories.
- Each category has its year total, its busiest month (for example "Busiest: March, 22 episodes")
  and a column chart of the twelve months. A category with no activity in the year shows
  "Nothing in {year}." instead of a chart.
- Month names come from the browser locale.

## Storage

Activity is stored in the `activity_month` table: one row per user, month and category, with a
count. Migration `0025_activity_month` creates it and does the backfill. Rows are added by upsert
on the first change in a month and never removed, so deleting an entry or a play does not change
past months.
