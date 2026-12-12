# Media detail UI

`/media/:id` (`frontend/src/features/media/`) shows one item from `GET /api/media/{id}`;
the library, search and relation links all point here.

* **Metadata**: cover and banner, display title plus every other title as an alias list,
  format, release status, season, dates, description, genres and tags, credits grouped by
  role, sources (external ids, linked when the provider gave a URL) and relations (linked to
  `/media/:relatedId`; related items are always local rows).
* **Library panel** (`LibraryPanel.tsx`): without an entry, a status picker and
  "Add to library" (`POST /api/library` with `media_id`). With one, the entry is loaded from
  `GET /api/library/{id}` (needed for `completed_unit_ids`) and edited as a form (status,
  score via the shared 0-100 <-> 0.5-10 helpers, progress, repeat count, dates, notes) sent
  in one `PATCH`. Backend validation errors (400) are shown inline and nothing is applied.
  "Remove from library" asks for confirmation first.
* **Units** (`UnitList.tsx`, grouping in `units.ts`): grouped by kind, then by season when
  `season_number > 0`. Each unit has a checkbox (`unit_ids` + `completed`; unchecking
  un-marks) and "Mark up to here" (`through_number` + `kind` for unseasoned groups; in
  season groups, where numbers restart, the ids of the group's units up to that one).
  Units with a future `released_at` are italic, dimmed and labelled "Unreleased". Groups
  render 100 rows at a time with "Show more". Without an entry the toggles are disabled;
  with no units a "No units known yet" note is shown.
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
