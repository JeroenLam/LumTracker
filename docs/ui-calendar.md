# Calendar UI

Page `/watch/calendar` (and `/read/calendar`) (`src/pages/CalendarPage.tsx`, feature code in `src/features/calendar/`),
backed by the endpoints in [calendar.md](calendar.md).

* **Week view** (Monday to Sunday). `?week=YYYY-MM-DD` (any day, snapped to its Monday) and
  `?type=` live in the URL; Previous/Next/Today buttons change the week. Releases are grouped by
  **local day** using the browser's IANA zone (`Intl`); the request is padded by one day each
  side because local days straddle UTC dates. Desktop shows seven columns, narrow screens a
  vertical agenda of days that have releases. Items link to `/{module}/media/:id` and are marked
  Consumed, Upcoming or Aired. The media-type filter is derived from `MEDIA_TYPES`.
* **New since last visit** panel: groups of new episodes/chapters from `GET /api/feed/new`.
  The marker is stored in `localStorage` under `lumtracker.lastVisit`; "Mark all seen" saves the
  response's `latest`. With no stored marker the last 7 days are queried.
* Only units with a provider release date appear; see the limitation in calendar.md.

Tests inject the zone and clock through the `timeZone` and `now` props of `CalendarView`.
