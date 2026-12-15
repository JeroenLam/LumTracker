# Home page ("Continue watching")

`/watch/home` is the Watch home. It answers "what do I watch next?" in one screen and is backed by a
single request, `GET /api/home?module=watch`. Everything is scoped to the signed-in user. `/` opens the
last used module's home, or the hub when that is the start page; the Read and Games homes are
`/read/home` and `/games/home` ([modules](modules.md#module-homes-hub-and-global-search)).

## Sections

| Section | What it shows |
| --- | --- |
| **Continue** | Library entries with status `current` that have at least one released unit left, most recently progressed first (`updated_at`), split into one sub-section per media type in the fixed order Anime, Movies, Series, Manga (only types that have entries, each heading with its count). Each card has the cover, title and year, the next unit ("S02E05 - Title"), an "N behind" badge when more than one unit is waiting, a progress bar, a prominent **+1** button and a link to the media page. |
| **New since your last visit** | The existing [new-units feed](ui-calendar.md) (`since` = the last-visit marker stored in the browser, shared with the calendar page; "Mark all seen" moves it). |
| **Coming up this week** | Releases in the next 7 days for every entry of your library except `dropped` ones (planning, current, paused, completed and repeating all count). The list is capped at 30 items. |
| **Up next from your planned list** | The first planned entries, oldest added first. |

Every section has an empty state. A user with no library entries at all sees a friendly
pointer to search and add something instead of the sections.

## API

`GET /api/home?limit=12&since=<ISO instant>&planned_limit=6`

* `limit` (1-50, default 12): most entries in `continue` **per media type**, so a long manga backlog cannot push anime out. The list keeps the `updated_at` order across types; the client groups it.
* `since` (default: 7 days ago): units announced after this instant feed `new_since`.
* `module` (`watch`, `read`, `games`; optional): only that module's media types in every section, `entry_count` included. See [Module-scoped APIs](modules.md#module-scoped-apis).
* `planned_limit` (1-20, default 6).

Response:

```json
{
  "entry_count": 12,
  "continue": [
    {
      "entry": { "...": "an EntryOut: media (localized title, cover, year, units_out), seasons, progress ..." },
      "next_unit": { "unit_id": 9, "kind": "episode", "season_number": 2, "number": 5,
                     "title": "The Return", "released_at": "2026-12-01T00:00:00Z" },
      "next_progress": 13,
      "behind": 4
    }
  ],
  "new_since": { "groups": [], "total_units": 0, "latest": null },
  "upcoming": [ { "...": "a calendar item" } ],
  "planned": [ { "...": "an EntryOut" } ]
}
```

`new_since` has the shape of `GET /api/feed/new`, `upcoming` items the shape of
`GET /api/calendar` items.
`upcoming` includes every status but `dropped`.

### How "next" and "behind" are computed

Counted units follow [`units_out`](library.md#values): whole-numbered units of the kind the media
is consumed in (episodes, chapters, the film), released when `released_at` is unknown or not in
the future. When a series has real seasons its specials (season 0) are ignored, so they never
become the next unit and are not counted as behind; media that only has specials (or no seasons)
is ordered by number.

Progress is recorded twice in LumTracker: the entry's `progress` counter (the quick +1, the
progress field) and per-unit records (marking units, Jellyfin/Plex). The home page honours both:

* `marked` = counted units with a per-unit record; `extra` = `max(0, progress - marked)`
  (consumed by counter only);
* `behind` = released units - (released marked units + `extra`); entries with `behind = 0`
  are not listed;
* `next_unit` = the (`extra` + 1)-th released unit without a record, ordered by season then number.
  With only the counter this is unit `progress + 1`; with units marked in order it is the first
  unmarked one.

`next_progress` is `progress + 1`: the **+1** button sends exactly that through the normal
entry update, so it also works offline (queued and replayed like the library's +1).

Entries without any unit rows use the announced `unit_count`: `behind` is `unit_count - progress`
and `next_unit` is `null` (the client shows "Episode N" from `next_progress`). If even the count
is unknown the entry is still listed with `behind = 0`.

The endpoint costs a fixed number of queries whatever the number of entries (one grouped
statistics query, one window-function query for the next units of the page, plus the shared
batched loaders of the library list).

## Frontend

`features/home/`: `HomeView` (sections), `ContinueCard`, `Sections` (new / upcoming / planned),
`api.ts` (`useHome`, `useContinueStep`), `labels.ts` (`nextLabel`). The query key lives under
`["library", "home"]`, so the existing library invalidation after a +1 or an offline sync also
refreshes the page. See [frontend.md](frontend.md).
