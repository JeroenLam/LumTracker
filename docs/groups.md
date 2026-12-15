# Library groups

A *group* combines library entries into one series: anime seasons, movies and OVAs, sequels,
spin-offs, a manga, a live-action adaptation. Any media types can be members. Code lives in
`backend/src/lumtracker/groups/` (router and service), the tables in
`backend/src/lumtracker/models/groups.py` (migration `0015`) and the UI in
`frontend/src/features/groups/`.

## Groups versus franchises

| | Franchise ([franchise.md](franchise.md)) | Group |
| --- | --- | --- |
| Origin | Computed from provider relations | Created by the user |
| Stored | No | Yes (`library_group`, `library_group_member`) |
| Members | Every connected work, tracked or not | Only the user's own library entries |
| Order and labels | Automatic (prequel/sequel chain, then date) | Chosen by the user, with a free-text label |
| Scope | Same for every user | Per user |

Both coexist. The franchise stays automatic; a group is explicit, so you can put an anime, its
movie and a live-action remake in one series even if no provider links them, or leave a side
story out. **Suggest from franchise** bridges the two: it lists your library entries in the
franchise of a work (in franchise order, with a label guessed from the format: `Season 1`,
`Movie`, `OVA`, `Manga`, ...) and lets you create or extend a group from them. Nothing is
created until you confirm.

## Rules

* An entry belongs to **at most one group** per user (`unique(entry_id)`); adding it to a
  second group is a `409`.
* Members are library entries, never bare media: a group disappears from an entry that leaves
  the library, and **deleting a group never deletes entries**.
* Groups are private to their owner. Another user's group or entry reads as `404`, exactly like
  library entries.
* Members have a 0-based `position` (kept dense: `0..n-1`) and an optional `label` (up to 100
  characters, blank means none).
* `cover_media_id` optionally picks the member whose cover represents the group; without it
  the first member's cover is used. It must be the media of a member and is cleared when that
  member leaves.
* Names are trimmed, internal whitespace collapsed, 1 to 200 characters. Names need not be
  unique.

## Aggregate progress

`completed_units / total_units` over the members whose media has a known `unit_count`:
`total_units` is the sum of those counts and `completed_units` the sum of each entry's
`progress` (capped at its count). Members with an unknown count (an airing series without a
total) are not part of either number; they are reported as `unknown_total_members` so the UI
can say so. `member_count` and `completed_members` (status `completed`) are also returned.

## API

All routes require authentication and use the caller's title language like the library.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/groups` | All groups by name, with members and aggregate progress |
| `POST` | `/api/groups` | Create: `{name, members?: [{entry_id, label?}], cover_media_id?}` |
| `GET` | `/api/groups/{id}` | One group |
| `PATCH` | `/api/groups/{id}` | Rename and/or set `cover_media_id` (`null` resets it) |
| `DELETE` | `/api/groups/{id}` | Delete the group (entries stay) |
| `POST` | `/api/groups/{id}/members` | `{entry_id, label?, position?}`; `409` if already in a group |
| `PATCH` | `/api/groups/{id}/members/{entry_id}` | `{label}` (`null` clears) |
| `DELETE` | `/api/groups/{id}/members/{entry_id}` | Remove a member (positions are renumbered) |
| `PUT` | `/api/groups/{id}/order` | `{entry_ids}`: every member exactly once, in the new order |
| `POST` | `/api/groups/suggest?media_id=` | Franchise candidates already in the library (see below) |
| `GET` | `/api/groups/library` | The library with groups collapsed (see below) |

Mutating routes return the updated group. Errors: `404` unknown/foreign group, entry or member;
`409` entry already in a group; `400` empty/too long name or label, a cover that is not a
member, an order that is not a permutation of the members.

### `POST /api/groups/suggest?media_id=`

Reads the franchise of `media_id` and returns `candidates`: the caller's library entries in it,
in franchise order, each with `group_id` (the group it is already in, or `null`) and a
`suggested_label`. Untracked works are not listed. A work without relations yields itself.
`404` for an unknown media id. It is a `POST` because it is an action, but it changes nothing.

### `GET /api/groups/library`

Same filters, sorting and `limit`/`offset` as `GET /api/library`, but `items` are either
`{"kind": "group", "group": ...}` or `{"kind": "entry", "entry": ...}` (an entry in no group,
unchanged), and paging counts items. A group appears where its first matching member would in
the plain listing. With filters, the group's `members` lists only the members that match, while
`member_count` and the progress totals always cover the whole group.

## UI

* **Library**: grouped is the **default view**. Without a `group` URL param each group is a
  section laid out like a franchise: a header (name linking to the group page, earliest year,
  "N entries", aggregate progress bar) with all members below it as normal entry cards (status
  tints, behind/airing badges, season rows, per-entry controls; `GroupSection`). With filters
  (status, type, hide completed, search) only matching members are listed and the header reads
  "N of M entries match"; a group with no matching member is not listed. Pagination counts
  items (a group is one item, whatever its size). Entries in no group look as usual, and a user without groups sees a plain library. *My groups* turns it
  off (`group=none`), *Group by franchise* selects franchise grouping (`group=franchise`); the
  choice is remembered in the `lumtracker_library` cookie and an explicit `group=`
  in the URL (e.g. an old `group=custom` bookmark) wins for that visit.
* **Member rows** (group page and manager): label, title, a progress bar
  (`ProgressBar` of the library), the progress text and score, and in-place editing through the
  same entry mutation as the library cards: -1/+1, status, score, *Open* (media page) and
  *Remove* from the group. The mutation updates every cached group optimistically (member row
  and aggregate bar) and then refetches everything under the `["library", ...]` query key.
  Reordering, labels and cover stay on the group page.
* **Groups page** (`/groups`, in the navigation): all groups and a form to create one.
* **Group page** (`/groups/:id`): rename, delete, aggregate progress and the manager: reorder by
  dragging or with the up/down buttons, edit labels (saved on blur), choose the cover, remove
  members, search your library to add entries, and *Suggest from franchise* for the first
  member's work.
* **Media page**: a *Groups* block (only for works in your library) shows which group the work
  is in, with its label and place, and otherwise offers adding it to an existing group, creating
  a group, or *Suggest from franchise*.

## Backup and restore

The JSON backup ([import-export.md](import-export.md)) carries a `groups` array (absent in
older backups, version stays `1`):

```json
"groups": [{"name": "Show Saga", "cover_entry_index": 0,
            "members": [{"entry_index": 0, "label": "Season 1"}, {"entry_index": 2, "label": "Movie"}]}]
```

Members refer to positions in `entries`, in group order. On restore, groups are recreated after
the entries: a group is matched to an existing one **by name**, so restoring twice changes
nothing. Members whose entry could not be restored, or that already sit in another group, are
skipped with a warning. The commit report gains `groups_restored`.

## Hiding completed entries

On a group's page the *Hide completed* button (shown once at least one member is completed) hides completed members so you can see what is left. The choice is kept in the URL as `?hide=completed`, so a reload or a shared link keeps it, and the page says how many entries are hidden. Hidden entries keep their place: positions are numbered by the full order, and the up/down buttons move an entry past the next *visible* one. The group's progress bar and totals always cover every member.
