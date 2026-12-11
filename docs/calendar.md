# Calendar and new-units feed

Two read-only endpoints, scoped to the signed-in user's library (`lumtracker.calendar`).
Times are always UTC ISO 8601; the client converts to its own time zone.

## `GET /api/calendar?start=YYYY-MM-DD&end=YYYY-MM-DD`

Units whose `MediaUnit.released_at` lies in `[start 00:00Z, end+1 day 00:00Z)` for media in
the user's library, ordered by release time. `start` and `end` are inclusive UTC dates; the
range may span at most 62 days (`422` beyond, or when `end < start`). Because the client groups
by local day, it should request a range padded by one day on each side and filter locally.

Each item carries the media summary (same shape as the library), `unit_id`, `kind`,
`season_number`, `number`, `title`, `released_at` and `consumed` (the user marked that unit).

**Limitation:** only units with a stored `released_at` appear. A releasing series for which
the providers give no per-unit dates (for example many MangaDex chapters or Jikan items
without `aired`) has no calendar entries; it is not guessed from broadcast schedules.

## `GET /api/feed/new?since=<ISO datetime>&limit=50`

Units announced (`MediaUnit.announced_at`, see [scheduler.md](scheduler.md)) strictly after
`since` for media in the user's library, grouped per media and unit kind and ordered newest
group first. A naive `since` is read as UTC. `limit` (1-200) caps the number of groups.

Back catalogue is excluded with the scheduler's own rule: only units whose `first_seen_at` is
at or after the user's entry creation count. Each unit belongs to exactly one group, so
re-polling with the returned `latest` never repeats units.

Response: `groups[]` (`media`, `kind`, `count`, `first_number`, `last_number`,
`announced_at` of the newest unit), `total_units` (all matches, ignoring `limit`) and `latest`
(newest announcement among all matches, `null` when none). Clients store `latest` as their
"last visit" marker.
