# Library UI

`/watch/library` and `/read/library` (`src/pages/LibraryPage.tsx`, components in
`src/features/library/`; `/library` redirects to the last used module) show the signed-in user's
entries from `GET /api/library?module=`. Each module lists only its own media types, and keeps its
own sort, view, grouping, page size and hide-completed settings in the library cookie (see
[frontend.md](frontend.md#modules-routes-and-switcher)).

* **Tabs** per status plus "All"; counts come from `GET /api/library/stats` (`by_status`,
  `total`). The status tabs and the media type chips count against each other, so the numbers
  match the list: `?type=` narrows the status counts and the status "All" to that type, and
  `?status=` narrows the type counts to that status (with *Paused* selected the chips show the
  paused entries per type and "All" is their sum). A facet never narrows itself, so every tab
  and chip stays visible; the text, genre and hide-completed filters do not change the counts.
* **Filters**: media type (one option per `MEDIA_TYPES` entry of the module, so a new type only needs
  config), debounced title text (`q`), genre (free text with suggestions from the loaded
  page; the API has no genre list endpoint), sort key and direction, pagination (24 per
  page by default, 48, 100 or 200 by choice, `limit`/`offset`, Previous/Next and
  "Page 1 of 3 · 1–100 of 292 entries").
* **URL state**: `status`, `type`, `q`, `genre`, `sort`, `dir`, `limit`, `page`; defaults are omitted.
  Changing any filter resets to page 1. Unknown values in the URL are ignored.
* **Views**: grid or list, remembered in the library settings cookie (see below). The [mobile layout](frontend.md#mobile-mode) is always a single-column list (the toggle is hidden) and moves genre, sort, grouping and hide-completed into a *Filter and sort* bottom sheet.
* **Speed**: other tabs and chips are prefetched and cached for a minute, a cold switch dims
  the old list and shows a progress bar instead of a blank panel; see
  [frontend.md](frontend.md#performance).
* **Quick edits** (`useUpdateEntry`, PATCH `/api/library/{id}`): `+1` progress (disabled at a
  known `unit_count`), score select and status select. The cached lists are updated
  immediately and restored if the request fails (an error is shown); lists and counts are
  refetched afterwards.
* **Scores** are stored 0-100 and shown as 0.5-10 in half steps; all conversion is in
  `score.ts` (`scoreToStars`, `starsToScore`, `formatScore`).
* Each entry links to `/{module}/media/:media_id` (the detail page is a separate issue).
* **Group by franchise**: a toggle (URL `group=franchise`) switches to
  `GET /api/library/franchises` ([franchise.md](franchise.md)). Entries are shown in one
  section per franchise, in watch/read order, with "N of M in your library"; pagination counts
  franchises. Filters, sort and view mode still apply.
* **My groups** (the default view): your own [groups](groups.md) are shown as sections like
  franchises: a header (name linking to the group page, year, "N entries" or "N of M entries
  match" when filters hide members, aggregate progress bar) and every matching member as a
  normal entry card below it, in grid and list view and on mobile; entries in no group look as usual
  (a user without groups sees the plain library, counted in entries). Backed by
  `GET /api/groups/library`. The grouping is `group=custom|franchise|none` in the URL; without
  a `group` param the saved choice applies (the library cookie, default
  `custom`). The *My groups* and *Group by franchise* toggles are exclusive; clicking an active
  one switches grouping off (`none`). Choosing a mode saves it and removes `group=` from the
  URL, an explicit `group=` in a bookmark wins without changing the saved choice.
  Members keep the card's own controls (+1, status, score, season rows); label, order and removal
  stay on the group page; see [groups.md](groups.md#ui).

## Saved library settings

Six settings are remembered across visits in one cookie, `lumtracker_library` (JSON, one year,
`SameSite=Lax`, `Secure` over HTTPS, readable by the page only because the app needs it; it holds no
credentials): the **grid/list** view, the **grouping** (my groups, franchise or none), the **sort
key**, the **sort direction** and **hide completed** (leave completed entries out of every library
listing; it is not applied while the *Completed* status tab is selected, and `?hide=completed` /
`?hide=none` override it for one view) and the **per page** size (24, 48, 100 or 200 entries per
page in the *Per page* control of the toolbar and of the mobile *Filter and sort* sheet, stored as
`pageSize`; `?limit=48` overrides it for one view; any other value falls back to 24). It applies to
the plain, franchise-grouped and my-groups listings, where a page counts entries, franchises and
items respectively. Changing it goes back to page 1, and a `page=` past the last page jumps to the
last one instead of showing an empty page. A value in the URL (`?sort=title`, `?group=none`, `?dir=asc`) wins
for that one view and is not saved, so shared and bookmarked links keep working; changing the
control saves it and drops it from the URL. Filters (status, type, search, genre) and the page
number stay in the URL only. A missing or corrupt cookie falls back to the defaults (grid, my
groups, recently updated). Clearing site cookies resets them. The cookie is per browser, not per
account, and is not synced between devices.

## Status tints

Entry cards are tinted by the entry's status so the state shows at a glance, in the grid, the
list and the mobile layout (and for the entries inside a group section), in light and dark
mode (`features/library/statusTint.ts`, a pure status -> Tailwind classes mapping):

| Status | Card |
| --- | --- |
| current, repeating | unchanged |
| planning | slightly lighter (more transparent in light mode, a lighter slate in dark mode) |
| completed | slight green tint |
| paused | slight orange tint |
| dropped | slight red tint |

The tints are low-alpha backgrounds with a matching border, so text keeps at least WCAG AA
contrast; colour is only a hint, the status is still shown as text in the card's status select.
