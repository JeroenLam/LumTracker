# Library UI

`/library` (`src/pages/LibraryPage.tsx`, components in `src/features/library/`) shows the
signed-in user's entries from `GET /api/library`.

* **Tabs** per status plus "All"; counts come from `GET /api/library/stats` (`by_status`,
  `total`) and are not narrowed by the other filters.
* **Filters**: media type (one option per `MEDIA_TYPES` entry, so a new type only needs
  config), debounced title text (`q`), genre (free text with suggestions from the loaded
  page; the API has no genre list endpoint), sort key and direction, pagination (24 per
  page, `limit`/`offset`, Previous/Next).
* **URL state**: `status`, `type`, `q`, `genre`, `sort`, `dir`, `page`; defaults are omitted.
  Changing any filter resets to page 1. Unknown values in the URL are ignored.
* **Views**: grid or list, remembered in `localStorage` (`lumtracker.library.view`).
* **Quick edits** (`useUpdateEntry`, PATCH `/api/library/{id}`): `+1` progress (disabled at a
  known `unit_count`), score select and status select. The cached lists are updated
  immediately and restored if the request fails (an error is shown); lists and counts are
  refetched afterwards.
* **Scores** are stored 0-100 and shown as 0.5-10 in half steps; all conversion is in
  `score.ts` (`scoreToStars`, `starsToScore`, `formatScore`).
* Each entry links to `/media/:media_id` (the detail page is a separate issue).
* **Group by franchise**: a toggle (URL `group=franchise`) switches to
  `GET /api/library/franchises` ([franchise.md](franchise.md)). Entries are shown in one
  section per franchise, in watch/read order, with "N of M in your library"; pagination counts
  franchises. Filters, sort and view mode still apply.
* **Group**: a toggle (URL `group=custom`, exclusive with the franchise toggle) shows your own
  [groups](groups.md) as collapsed cards with an aggregate progress bar, expandable to labelled
  members; entries in no group look as usual. Backed by `GET /api/groups/library`.
