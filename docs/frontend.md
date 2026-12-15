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
  src/modules/        # module registry (Watch, Read, Games) and useModules(), see modules.md
  src/navigation.ts   # global sidebar entries (Settings) and Settings tabs
  src/routes.tsx      # route table (module routes under /watch, /read, /games)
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
2. Add a route under the shell in `src/routes.tsx`: in `mediaModuleRoutes` (or `gamesRoutes`) for a module screen, next to `settings` for a global one.
3. Add the entry to the module's `navItems` in `src/modules/registry.ts` (relative `to`, an icon from `src/layout/icons.tsx`, `tab: true` for a mobile tab) if it belongs in a module's sidebar, a `NAV_ITEMS` entry in `src/navigation.ts` for a global one, or a `SETTINGS_TABS` entry plus a child route of `settings` if it is a Settings tab.
4. Give it a mobile layout if the desktop one does not work on a phone (see [Mobile mode](#mobile-mode)).
5. Test with `mockApi` and `renderApp` (see `src/auth/auth.test.tsx`); unmocked requests
   fail the test instead of reaching the network.

## Modules (routes and switcher)

The app is three sections, each with its own URL prefix: `/watch/*` (anime, movies, series),
`/read/*` (manga, books later) and `/games/*` (the board game screens, see [Games](#games)).
Watch and Read share the same screens (`mediaModuleRoutes` in `src/routes.tsx`: `home`,
`library`, `search`, `discover`, `calendar`, `stats`, `groups`, `groups/:id`, `media/:id`); the
module comes from the URL, so the same page component serves both. Settings, `/login`
and `/setup` stay global. The module registry (`src/modules/registry.ts`) says which media types
and nav entries a module has; see [modules.md](modules.md#frontend).

* **Which module am I in.** `useCurrentModule()` reads the first path segment; on a global page
  (Settings) it is the last used module, else Watch. `ModuleRoute` (the element of each prefix)
  remembers the module in `localStorage` (`lumtracker_module`) and keys its outlet by module, so
  switching remounts the page and per-module state starts fresh.
* **Links stay in the module.** Never hard-code `/library` or `/media/5`. Use
  `const mp = useModulePath(); <Link to={mp("/media/5")}>`.
* **Module-scoped requests.** Every request that lists media passes `module`: the library,
  franchises, groups/library and library stats (`LibraryParams.module`, so it is part of the
  query key), home, search, discover, calendar, feed and stats (the hook reads
  `useCurrentModule()`). Query keys contain the module, so the two caches never mix; prefetching
  only plans the module's own chips. Type chips (library, search, discover, stats, calendar) come
  from `mediaTypesOfModule(module)`, so adding `book` to the Read module is a registry change
  (plus a `MEDIA_TYPES` entry). A `?type=` of another module is ignored. The groups list
  (`GET /api/groups`, not module-aware) is filtered client-side to groups with a member of the
  module (empty groups show everywhere).
* **Module homes.** Each module's first entry is *Home* at `/{watch,read,games}/home`: Watch's is
  `HomeView` (continue, new since your last visit, coming up, planned), Read's is `ReadHomeView`
  (reading now with page progress and a +1 page, *Want to read*, recently finished) and Games'
  is `GamesHomePage` (counts, Log a play, recent plays). `useModuleHome(module, since)` fetches a
  module's home data for any module (the hub uses it for each card).
* **Hub.** `/hub` (`HubPage`, `src/features/hub/`) has one card per enabled module with its counts,
  what is in progress or the last play, and a link to its home. With fewer than two enabled
  modules it opens the one left. It is the start page when the user chose it, see below.
* **Start page.** Settings > General > *Start page* (`StartPageSection`) chooses *Last module* (the
  default) or *Hub* for `/` (`LegacyRedirect`). It is a per-browser preference in `localStorage`
  (`lumtracker_start_page`, `src/modules/startPage.ts`, read with `useStartPage()`), like the last
  module. It is only offered with more than one module visible.
* **Global search.** `GlobalSearch` (`src/features/search/`) is the search box of both shells: the
  header on desktop, the top bar on mobile. It runs one request per enabled module (`useGlobalSearch`):
  the module's library titles (`GET /api/library?q=`) and provider results (`GET /api/search` with
  `module`) for Watch and Read, and the games list (`GET /api/games?q=`) plus the players whose name
  matches for Games. Hits are grouped by module; a library title opens its page, a provider title
  its media page when LumTracker has the work, else the module's search for it. Keys: `/` focuses
  the box from anywhere that is not a text field, Enter opens the first hit, ArrowDown moves into the
  results, ArrowUp and ArrowDown move between them, Escape closes the list (a second Escape leaves
  the box). The requests start at two characters, after a short debounce, and only while the list
  is open.
* **Old URLs.** `/`, `/home`, `/library`, `/search`, `/discover`, `/calendar`, `/stats`, `/groups`
  and `/groups/:id` redirect (`LegacyRedirect`, query string and hash kept) into the last used
  module if it is enabled, else the first enabled one. `/home` therefore opens the last module's
  home (Watch's when none was used), and `/` opens the hub when that is the start page. `/media/:id` (`MediaRedirect`) loads the
  media (a "Opening" spinner shows meanwhile) and goes to the module that owns its type; opening
  a media page under the wrong module (a manga at `/watch/media/7`) does the same. The PWA
  `start_url` stays `/library`, which redirects like any other bookmark.
* **Switcher.** `ModuleSwitcher` lists the enabled modules: in the desktop sidebar under the logo
  and at the top of the mobile *More* sheet. Each entry opens that module's home (`moduleHome`).
  With a single enabled module it is not shown. (A hidden module's URLs still keep the same screen
  when they redirect, `switchTarget`.)
* **Hidden modules.** Settings > General > Modules (`ModulesSection`, `useSetHiddenModules`)
  hides modules; the last visible one cannot be hidden. A hidden module's URLs redirect (same
  screen) to the first enabled module and it is never remembered. While `/api/modules` loads, or
  fails (offline), every module counts as enabled.
* **Library cookie.** `lumtracker_library` keeps Watch's settings at the top level (the format
  before modules, so an old cookie keeps working) and the other modules' under their id
  (`{"view":"list","read":{"sort":"title"}}`); `readPrefs(module)` / `writePrefs(change, module)`.
  A module without saved settings uses the defaults.
* **Debug panel** shows the active module and the enabled ones (`module:` line in the report).
* **Mobile tab bar** is per module: each module's `tab: true` entries (Watch and Read: Home,
  Library, Search, Calendar; Games: Home, Games, Players, Log play) plus *More*. On the hub, which
  belongs to no module, the bar shows the last used module's tabs and none is marked active.

## Read

The Read module (`/read/*`) runs the same screens as Watch and offers manga and books. Its
differences are in the data, not the routes: the library's type chips come from the module
(Manga, Books), a book's progress is a page counter (`formatPage`, "Page 212 of 480"), a book card
shows its authors and year and publisher, and `/read/media/:id` renders `BookDetail`
(`features/media/BookDetail.tsx`) instead of the watch detail. The page counter and its +1, +10
and *Mark finished* controls are `BookProgress` (`features/media/BookProgress.tsx`, clamped by
`clampPage` in `bookPages.ts`), above the entry form in *Your library*. The full UI description
is in [books.md](books.md#ui).

## Games

`src/features/games/` holds the Games module screens (`GamesHomePage`, `GamesLibraryPage`,
`GamePage`, `PlayersPage`, `PlayFormPage`), `api.ts` (TanStack Query hooks, all keys under
`["games"]`, every mutation invalidates them) and `playForm.ts` (form state, validation, winner
preview, payload). Controls use `ui.ts` classes with a 2.75rem minimum height; the add-game flow is
a `FormSheet` (inline on desktop, full-screen on mobile). Routes and behaviour: [games.md](games.md#ui). The stats page (`GamesStatsPage`, `HeadToHead`, `StatsTables`) uses a shared `DataTable` that renders a sortable table on desktop and stacked cards with a *Sort by* select in mobile mode.

## Navigation

`src/layout/Shell.tsx` picks the chrome from the [UI mode](#mobile-mode): `DesktopShell` (below) or `MobileShell`. `DesktopShell` is a Sonarr-style layout: a fixed dark sidebar (220px, dark in both
themes) with the logo, the primary entries (Home, Library, Groups, Search, Discover, Calendar,
Stats; Games has Home, Games, Players, Log play, Stats) from the current module's `navItems`, a [module switcher](#modules-routes-and-switcher) under the logo and Settings pinned at the bottom, and a slim header above the content with the section
name, theme toggle, user name and *Sign out* (local mode). The active entry has a coloured left
accent bar and a highlighted background (`aria-current="page"`). A module's entries come from its
`navItems` in `src/modules/registry.ts` (relative `to`, `label`, `icon`, `group` of `primary` or
`bottom`, plus `adminOnly`, `end` and `tab`); global entries (Settings) from `NAV_ITEMS` in
`src/navigation.ts`. Below `md` the sidebar is a slide-over menu opened by the hamburger button in the header
(`aria-expanded`, `aria-controls`); Escape, a click on the overlay or any navigation closes it.
The offline banner and install hint sit under the header.

Settings is a single entry; its pages are route-based tabs (General, Sources, Automation, Import / export,
Integrations), see [ui-settings](ui-settings.md#tabs). Provider switches live on the Sources tab.
The old `/automation` and `/import-export` URLs redirect to `/settings/automation` and
`/settings/import-export` (query string and hash kept).

## Mobile mode

The frontend has two layouts, **desktop** and **mobile**. Which one is used is the *UI mode*:
`useUiMode()` (`src/ui/useUiMode.ts`) returns `{ mode, setting, detected, setSetting }`, where
`setting` is what the user chose (**Auto**, **Mobile** or **Desktop**), `detected` is what Auto
would pick right now and `mode` is the layout in use. `UiModeProvider` (mounted once, as the root
route element in `src/routes.tsx`) keeps it up to date and mirrors `mode` onto
`<html data-ui-mode="mobile|desktop">`. `useIsMobile()` is the shorthand for `mode === "mobile"`.

**Detection (Auto).** Mobile when the viewport is narrower than 768px (`(max-width: 767.98px)`)
**or** the device is a touch-first *phone*: `(pointer: coarse) and (hover: none)` and the shorter
side of the physical **screen** (`screen.width` / `screen.height`) is under 768 CSS px. Using the
screen, not the viewport, keeps a phone on the mobile layout when the browser lays pages out wider
(Chrome's *Desktop site* mode uses about 980px) or the page is zoomed out. Touch tablets and
foldables with a wide viewport get the desktop layout, which uses their space better; a narrow
split-view window on a tablet is still mobile. These are `matchMedia` queries with change
listeners (`src/ui/detect.ts`), so a window resized across the breakpoint or a rotated phone
switches layout without a reload. There is no user-agent sniffing.

**Override.** *Settings > General > Display > Layout* (Auto / Mobile / Desktop) is stored per user
on the server (`ui_mode` in `GET` / `PATCH /api/me/preferences`, in the generic `user_preference`
table, so no migration) and mirrored in the `lumtracker_ui` cookie (`{"mode":"mobile"}`, one year,
`SameSite=Lax`, `Secure` over https; `src/ui/prefs.ts`, same pattern as the library cookie). The
provider starts from the cookie, so the first paint already uses the saved mode; once the
preferences have loaded the server value wins and the cookie is rewritten (`UiModeSync`, so another
device's choice reaches this one). A missing or corrupt cookie reads as Auto. Forcing Mobile on a
desktop browser gives a centred, phone-width (480px) column; on any touch-first device the mobile layout
always fills the width (bottom sheets included), also when the page is laid out wider than the
screen (*Desktop site* mode, a small Android display size). Forcing Desktop on a phone gives the normal responsive desktop layout (hamburger menu, no
horizontal scrolling).

**Debug mode.** *Settings > General > Display > Debug mode* shows a small floating panel (bottom
left, above the tab bar on mobile) with the app version (`GET /api/version`), the layout setting,
what Auto picks and the layout in use, what the browser reports (page layout size, screen size,
pixel ratio, touch-first), whether the app is installed and a service worker is active, and the
user agent. *Copy* puts the same lines on the clipboard for bug reports, *Hide details* collapses
the panel and *Turn off* switches it off. The switch is per browser (`localStorage` key
`lumtracker_debug`, `src/debug/`), not per account, because it describes this device; it works in
production builds. Use it first when the layout looks wrong on a phone: *Desktop site* mode, a
small Android display size or zoom show up as a layout width far above the screen width.

**UI scale.** *Settings > General > Display > UI scale* (80% to 300%, default 100%) zooms the whole
interface in this browser, for screens where everything renders too small (a phone that shows pages
zoomed out, a small Android display size) or too large. It sets the root font size, which every
`rem`-based size follows (text, spacing, controls, icons, the 44px touch targets and the sidebar
width), so new components should use Tailwind's rem-based sizes, not `[Npx]` values. It is stored in
`localStorage` (`lumtracker_scale`, `src/ui/scale.ts`) and applied by an inline script in
`index.html` before the first paint, so there is no flash at 100%. Debug mode lists the active scale.

**Escape hatch.** The footer of the mobile layout has *Switch to desktop view*; the desktop footer
shows *Switch to mobile view* whenever Auto would pick mobile (a narrow window or a phone forced to
desktop). Both save the choice like the setting does (`useSetUiMode`).

**What the mobile layout does** (`src/layout/MobileShell.tsx`): a slim top bar (page title, back
button on detail pages, theme toggle), a bottom tab bar (Home, Library, Search, Calendar, *More*;
`MOBILE_TAB_PATHS` in `src/navigation.ts`) and a *More* sheet with the other `NAV_ITEMS` (Groups,
Discover, Stats, Settings) and sign-out. Controls are at least 44px (a rule in `src/index.css`
keyed on `data-ui-mode`, plus component classes), nothing is hover-only, the bar and sheets honour
`env(safe-area-inset-*)` (the viewport meta has `viewport-fit=cover`) and use `dvh` so the on-screen
keyboard does not shift them. The offline banner, install hint, offline queue and +1 sync are
shared with the desktop layout. Page headings (`PageTitle`) are screen-reader-only because the top
bar shows the title. Specific changes:

- Library: always a single-column list with progress bars and collapsed season rows; filter, sort,
  grouping and hide-completed move into a bottom sheet (*Filter and sort*) next to the search box.
- Media page: sections (`Section`) are accordions in the usual order, *Genres and tags* and *Your
  library* open, the rest closed, under a compact poster and title header.
- Forms (`FormSheet`): the automation rule form and the connector form open as full-screen sheets.

**Adding a mobile layout to a page.** Prefer one component that switches on `useIsMobile()` over
two pages, and avoid raw media queries for what the mode controls (Tailwind `sm:`/`md:` classes
are still fine for ordinary responsiveness inside one layout). The building blocks:
`components/Section` (heading on desktop, accordion on mobile), `components/Sheet` (`bottom` or
`full` modal sheet, Escape/backdrop/close button), `components/FormSheet` (inline on desktop, full
sheet on mobile), `components/PageTitle`. In tests, `mockViewport({ narrow, touch })` from
`src/test/utils.tsx` fakes `matchMedia` for the detection queries (and `set` simulates a resize);
without it jsdom matches nothing, so tests get the desktop layout.

## Home

The Watch home (`/watch/home`, first in the Watch navigation): continue cards with a one-tap
+1, new releases, coming up and planned picks, from `GET /api/home?module=watch`. `/` goes to the
last used module's home, or to the hub when that is the start page. See [home](home.md) and
[modules](modules.md#module-homes-hub-and-global-search).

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

## Performance

Switching library tabs should feel instant, so the listing is cached, prefetched and never blanks.

* **One query builder.** `features/library/queries.ts` builds the key, fetcher and cache times of
  every listing (`flatQuery`, `franchiseQuery`, `groupsQuery`; `listQuery(params)` picks the one
  the page shows). The hooks (`useLibraryList`, `useLibraryFranchises`, `useGroupedLibrary`) and
  the prefetcher both call them, so a prefetched entry is exactly the entry the page reads. Never
  write a listing key by hand.
* **Cache times.** Listings: `staleTime` 60 s, `gcTime` 10 min (`LIST_STALE_MS`, `LIST_GC_MS`);
  stats (the tab counts): 5 min; media page: 30 s. Every mutation still calls
  `invalidateQueries({ queryKey: ["library"] })` (all listings, groups and stats, also the
  inactive prefetched ones), and `useUpdateEntry` patches every cached list, group and franchise
  shape optimistically, so a longer `staleTime` never shows data older than the last change.
  Invalidated listings are shown from cache while they refetch.
* **Prefetch** (`features/library/prefetch.ts`, `api/prefetch.ts`). Once the current listing has
  loaded, the other status tabs, the other media-type chips and the next page are queued for the
  current grouping, sort and filters, in idle time, at most 2 requests in flight
  (`prefetchSoon`). Tabs and chips whose stats count is zero are skipped, fresh or in-flight
  entries are never requested again, and the plan is dropped when the view changes. Pointer
  enter, focus, pointer down and touch start on a tab or chip fetch it at once (`prefetchNow`).
  Cards prefetch the media page after the pointer rests on them for 120 ms
  (`usePrefetchMedia`, same key as `useMedia`). Nothing is prefetched offline, with Data Saver
  (`navigator.connection.saveData`), on a 2G link or in a hidden tab (`canPrefetch`).
* **Pending state.** `keepPreviousData` keeps the old list on a cold switch; after 120 ms it is
  dimmed and a thin progress bar (`data-testid="library-progress"`) runs along the top. The panel
  has `aria-busy` and a polite live region says "Loading library". Cached switches never show
  either. The clicked tab or chip is highlighted immediately.
* **Rendering.** Pages hold 24 items by default, up to 200 (`LibraryParams.pageSize`, `PAGE_SIZES`; the size is part of every listing query key, so prefetched pages match). `EntryItem` is memoized (the `onUpdate` callback is stable);
  covers use `decoding="async"` and explicit dimensions, lazy except the first six.
* **Offline cache** (`pwa/persist.ts`) keeps every `library` query, so prefetched listings are
  persisted too; the blob is capped at about 2M characters, dropping the least recently fetched
  queries first (`capState`). A 200-entry page is about 160 KB of JSON (250 KB for my groups), so the budget still holds the freshest eight or so.

To add a list that prefetches: put its key and fetcher in one builder function that takes the
params (with `staleTime`/`gcTime`), use it in the hook (`useQuery({ ...builder(p), enabled })`),
keep the key under `["library", ...]` so mutations invalidate it, and call
`prefetchSoon(client, builder(next))` / `prefetchNow` from the neighbours you want warmed. Add a
test that the request is made once and that a cached switch makes none.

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
