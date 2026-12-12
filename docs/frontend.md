# Frontend

React 19 + TypeScript + Vite, styled with Tailwind CSS v4. It is built in the Docker image's
first stage and served by FastAPI from `/app/static`, so there is still one container.

## Layout

```
frontend/
  openapi.json        # generated from the backend (make openapi), committed
  src/api/            # typed client (openapi-fetch) + generated schema.d.ts
  src/auth/           # status/login/setup/logout hooks, RequireAuth route guard
  src/layout/Shell.tsx
  src/pages/          # one file per screen
  src/config/mediaTypes.ts
  src/navigation.ts   # sidebar entries (icon, group) and Settings tabs
  src/routes.tsx      # route table (feature issues add routes here)
  src/test/           # test setup and helpers (mockApi, renderApp)
```

## Commands

| Command | Does |
| --- | --- |
| `make frontend-install` | `npm ci` |
| `make dev-frontend` | Vite dev server on :5173, proxying `/api` to `localhost:8000` |
| `make frontend-check` | lint, typecheck, tests, production build (what CI runs) |
| `make openapi` | regenerate `openapi.json` and `src/api/schema.d.ts` from the backend |

For development run the backend (`uvicorn lumtracker.main:create_app --factory`) and
`make dev-frontend` side by side; cookies work because Vite proxies to the same origin.

## API client

Types come from the backend's OpenAPI document, so a backend change that breaks the UI
fails `tsc` instead of production. After changing any endpoint run `make openapi` and
commit both generated files; a backend test (`test_openapi_export.py`) fails if
`openapi.json` is stale. Use the helpers in `src/api/client.ts`:

```ts
const data = unwrap(await api.GET("/api/library", { params: { query: { status: "current" } } }));
```

`unwrap` throws an `ApiError` carrying the backend's message, which TanStack Query exposes
as `error`; `errorMessage()` turns any error into display text.

## Authentication in the UI

`useAuthStatus()` (backed by `GET /api/auth/status`) drives everything. `RequireAuth` guards
the whole app shell and redirects to `/login`, remembering where the user was heading. The
login page doubles as first-run setup when the backend reports `setup_required`. In
reverse-proxy mode there is no password form and no sign-out button.

## Adding a media type

Add one entry to `MEDIA_TYPES` in `src/config/mediaTypes.ts` (id, label, unit naming).
Tabs and labels are derived from it; unknown types degrade to a generic label rather than
breaking. Set `single: true` for a one-unit type (films): progress renders as
"Watched"/"Not watched" and the quick action marks it watched (see [movies-series.md](movies-series.md)).

## Adding a screen

1. Create `src/pages/FooPage.tsx`.
2. Add a route under the shell in `src/routes.tsx`.
3. Add a `NAV_ITEMS` entry in `src/navigation.ts` (with an icon from `src/layout/icons.tsx`) if it belongs in the sidebar, or a `SETTINGS_TABS` entry plus a child route of `settings` if it is a Settings tab.
4. Test with `mockApi` and `renderApp` (see `src/auth/auth.test.tsx`); unmocked requests
   fail the test instead of reaching the network.

## Navigation

`src/layout/Shell.tsx` renders a Sonarr-style layout: a fixed dark sidebar (220px, dark in both
themes) with the logo, the primary entries (Home, Library, Groups, Search, Discover, Calendar,
Stats) and Settings pinned at the bottom, and a slim header above the content with the section
name, theme toggle, user name and *Sign out* (local mode). The active entry has a coloured left
accent bar and a highlighted background (`aria-current="page"`). Entries come from `NAV_ITEMS`
in `src/navigation.ts` (`label`, `icon`, `group` of `primary` or `bottom`, plus `adminOnly` and
`end`). Below `md` the sidebar is a slide-over menu opened by the hamburger button in the header
(`aria-expanded`, `aria-controls`); Escape, a click on the overlay or any navigation closes it.
The offline banner and install hint sit under the header.

Settings is a single entry; its pages are route-based tabs, see [ui-settings](ui-settings.md#tabs).
The old `/automation` and `/import-export` URLs redirect to `/settings/automation` and
`/settings/import-export` (query string and hash kept).

## Home

The landing page (`/` redirects to `/home`, first in the navigation): continue cards with a one-tap
+1, new releases, coming up and planned picks, from `GET /api/home`. See [home](home.md).

## Library

Every entry (grid card and list row) shows a thin progress bar under the progress text: completed
units over the units that are out now (`media.units_out`, falling back to `unit_count`; see
`unitsTotal` in `features/library/progress.ts` and [library.md](library.md#values)) (a movie counts as one unit). A completed entry is drawn full,
and an unknown total gives a striped, value-less bar. It is a `role="progressbar"` labelled
"Progress for <title>" with `aria-valuenow`/`aria-valuemax` (omitted when indeterminate). Its
height is fixed, so there is no layout shift.

### Per-season progress and release year

Entries with two or more seasons (`entry.seasons`) replace the single bar with
`features/library/SegmentedProgress.tsx`: one `ProgressMeter` segment per season (specials last and
dimmed), separated by small gaps and filled by that season's `completed_count` / `unit_count`.
Segment width is the season's share of all episodes, never below 8 % (`segmentShares` in
`seasons.ts`) so a two-episode season stays visible. Each segment is a `role="progressbar"` named
"Season 2: 5 of 12" with the same text as its tooltip, the set is a `role="group"`, and a compact
`aria-hidden` legend ("S1 12/12 · S2 5/12 · SP 1/2") sits under the bar on one truncated line, so
nothing shifts. `EntryProgress` picks the segmented bar or the unchanged single bar (anime, manga,
films, single-season series) and is used by library cards (grid and list) and group members
(`MemberControls`); the group card's aggregate bar stays a unit total. Season expander below is kept.

The release year comes from `media.year` (start date's year, else `season_year`, else null) and is
shown with the format ("2023 · TV", `features/library/meta.ts`) on grid cards, list rows and group
member rows; a group card shows the earliest year among its members.

### Behind and next-release badges

`features/library/ReleaseBadges.tsx` shows small badges from the entry's `behind`,
`media.airing` and `media.next_release` (see `docs/library.md`): an amber `3 behind` (only when
above zero; the entry is current, repeating, paused or completed), a subtle green `caught up`
(only for airing media at zero while current/repeating) and `Next: S02E05 in 2d 4h`. The next
badge is hidden for completed and dropped entries. They sit on a wrapping line under the title/meta on grid
cards, list rows and group member rows (the line is only rendered for entries that can show one,
`hasReleaseBadges`), and the collapsed group card sums `N behind` across its members. The segmented
progress bar is untouched.

All logic is in `features/library/release.ts`: `formatRelativeRelease(at, now)` (local time zone:
`in 25m`, `in 3h`, `tomorrow`, `in 2d 4h` under three days, `Fri 20:00` under a week, then
`Jan 14`), `unitLabel` (`S02E05`, `Ep. 5`, `Ch. 112`, none for a film) and `nextBadge`. Text is
computed at render with no timer, so it refreshes on remount or refetch only; the `title` and a
screen-reader-only suffix carry the exact local date and time.

### Season rows

`features/library/SeasonRows.tsx` splits a series per season, Sonarr style. `EntryItem` mounts
`SeasonsExpander` (grid card and list row): a "Seasons" chevron button with `aria-expanded` /
`aria-controls`, collapsed by default and not persisted anywhere. It renders nothing when
`entry.seasons` is empty, so seasonless media (anime, manga, films) show no expander. Open, it shows
`SeasonRows`: one row per season (specials last) with the season name and year, a state badge
(not started / watching / completed), the season score, "done / total episodes", a
`ProgressMeter` labelled "Progress for Season N of <title>" and a "Watched" / "Unwatch" button
(`useMarkSeason`, `POST /api/library/{id}/seasons/{n}/units`; disabled while offline). The data
comes from the `seasons` summary on the library responses (see `docs/library.md`).

`SeasonRows`, `SeasonsToggle` and `SeasonsExpander` are exported for reuse (for example by group
members): they only need `{id, seasons, media: {title}}`. `ProgressMeter` is the entry-independent
progress bar that `ProgressBar` is built on.
The library opens with your own groups collapsed into cards (the default; `group=none` or the
*My groups* toggle turns it off, the choice is saved in the `lumtracker_library` cookie). Group member rows reuse
the same progress bar and entry mutation, see [groups.md](groups.md#ui).

Above the other filters sits a row of media-type chips (All plus one per entry in
`config/mediaTypes.ts`, with counts from `GET /api/library/stats`). The chip is stored as `type=`
in the URL together with `status`, `q`, `genre`, `sort`, `dir` and `page`, and sent to the list
endpoint as `media_type`. Counts are per type across the whole library, not narrowed by the
other filters.

## Calendar

See [ui-calendar](ui-calendar.md).

## Search

See [ui-search](ui-search.md).

## Media detail

See [ui-media](ui-media.md).

## Import / export

A Settings tab. See [ui-import-export](ui-import-export.md).

## Automation

A Settings tab. See [automation.md](automation.md#ui).

## Settings

See [ui-settings](ui-settings.md).

## Integrations

A Settings tab (administrators). See [ui-integrations](ui-integrations.md).

## Theme

Light/dark follows the OS until the user toggles, then the choice is remembered. A small
inline script in `index.html` applies it before first paint to avoid a flash.

## Progressive web app

Installable, with an offline shell, a read-only offline library and a queued quick +1. See
[pwa](pwa.md).
