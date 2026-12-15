# Media detail UI

`/watch/media/:id` and `/read/media/:id` (`frontend/src/features/media/`) show one item from
`GET /api/media/{id}`; the library, search and relation links all point here. The old `/media/:id`
redirects to the module that owns the title's type.

* **Section order** (top to bottom): header (cover, title, library status, facts: format, status,
  season, dates, units, average score), genre and tag chips (wrapping row directly under the
  header), *Your library* (plus integrations), *Groups*, *Units* (grouped by season; omitted when
  the work has no units and no known unit count), *Where to watch* (movies and series with a TMDB
  id only; see [streaming.md](streaming.md)), *Description*, *Also known as*, *Credits*,
  *Sources*, then the franchise, similar works and relations blocks. Empty sections render
  nothing. *Wrong match?* (the relink panel) is opened from the library form and appears at the
  end of the *Your library* section. Single column at every width.
* **Metadata**: cover and banner, display title plus every other title as an alias list,
  format, release status, season, dates, description, genres and tags, credits grouped by
  role, sources (external ids, linked when the provider gave a URL) and relations (linked to
  `/media/:relatedId`; related items are always local rows).
* **Refresh now** (header, `RefreshNowButton.tsx`): `POST /api/media/{id}/refresh` forces a
  full re-fetch of this item from its sources (no schedule, no caches; your disabled sources are
  skipped, nothing is announced) and replaces the page data with the result. Failures are shown
  next to the button.
* **Library panel** (`LibraryPanel.tsx`): without an entry, a status picker and
  "Add to library" (`POST /api/library` with `media_id`). With one, the entry is loaded from
  `GET /api/library/{id}` (needed for `completed_unit_ids`) and edited as a form (status,
  score via the shared 0-100 <-> 0.5-10 helpers, progress, repeat count, dates, notes) sent
  in one `PATCH`. Backend validation errors (400) are shown inline and nothing is applied.
  "Remove from library" asks for confirmation first.
* **Seasons** (series whose episodes have `season_number > 0`): episodes are grouped under
  "Season N" headings (season 0 is "Specials"), each showing done/total, the year of its
  earliest release date and the episode count (derived from the units; providers do not send
  season names yet), a progress bar, a collapse toggle, "Mark season watched" (releases only;
  "Mark season unwatched" once complete), and, with a library entry, a score selector for that
  season (`PUT`/`DELETE /api/library/{id}/seasons/{n}/score`, stored 0-100, shown with the
  shared 0.5-10 helpers; independent of the overall score). With more than one season a
  "Seasons" jump bar scrolls to and expands a season; up to 3 seasons all start expanded,
  beyond that only the current one (first with unwatched episodes). Episodes of seasonal
  series are labelled `S02E05` everywhere on the page (checkbox names, "Mark up to S02E05"),
  within a season "Mark up to here" also marks the earlier seasons.
* **Latest chapter**: manga with a known latest chapter list it among the facts under the title
  as `ch. 1123 (MangaUpdates, 2 days ago)` (number, source, age); decimals are kept. On library
  cards, rows and group members the same text sits next to the behind badge (hidden for dropped
  entries).
* **Units** (`UnitList.tsx`, grouping in `units.ts`): grouped by kind, then by season when
  `season_number > 0`. Each unit has a checkbox (`unit_ids` + `completed`; unchecking
  un-marks) and "Mark up to here" (`through_number` + `kind` for unseasoned groups; in
  season groups, where numbers restart, the ids of the group's units up to that one).
  Units with a future `released_at` are italic, dimmed and labelled "Unreleased". Groups
  render 100 rows at a time with "Show more". Without an entry the toggles are disabled;
  a work with a known unit count but no entries shows a note, and a work with neither omits the section.
* **Franchise** (`features/franchise/FranchisePanel.tsx`, `GET /api/media/{id}/franchise`,
  see [franchise.md](franchise.md)): an ordered list of the franchise's works with your status
  and progress per part, links to each, the current work highlighted, and a note when the
  franchise was truncated. Hidden when the work has no related works.
* **Groups** (`features/groups/GroupsPanel.tsx`, see [groups.md](groups.md)): shown for works in
  your library; the group the work is in (with label and place), or add it to a group, create
  one, or pre-fill one with *Suggest from franchise*.
* **States**: spinner while loading, a "Not found" page on 404 (or a non-numeric id), an
  inline error for anything else.

After any change the media, entry and library queries are invalidated so the library
screens stay in sync; the unit mutation also writes the returned entry into the cache.

In the [mobile layout](frontend.md#mobile-mode) the sections below the header are accordions in the same order (*Genres and tags* and *Your library* open, the others collapsed) under a compact poster and title.
