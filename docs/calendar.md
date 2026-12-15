# Calendar and new-units feed

Read-only endpoints (plus a subscribable iCalendar feed, below), scoped to the signed-in user's library (`lumtracker.calendar`).
Times are always UTC ISO 8601; the client converts to its own time zone.

## `GET /api/calendar?start=YYYY-MM-DD&end=YYYY-MM-DD`

Both `GET /api/calendar` and `GET /api/feed/new` take an optional `module` (`watch`, `read`, `games`) that leaves out media of other modules; see [Module-scoped APIs](modules.md#module-scoped-apis).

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

## iCalendar feed (subscribe from a calendar app)

`GET /api/calendar.ics?token=<feed token>` returns an RFC 5545 `text/calendar` document of the
token owner's upcoming releases, so the URL can be added to Google Calendar, Apple Calendar,
Thunderbird and similar apps. It covers released-at dates from 14 days ago to 365 days ahead
for media in the user's library (same source as `GET /api/calendar`, so the same limitation
about missing per-unit dates applies).

**Authentication.** Calendar apps cannot send headers or cookies, so this is the one
deliberate exception to "every route needs a session or API key" (it is marked `@public`,
see [auth.md](auth.md)). The credential is a per-user random feed token (`lcal_...`, 256 bits)
that grants nothing but this one read-only feed:

- stored only as a SHA-256 digest, compared in constant time; the plaintext is returned once,
  by the call that creates or rotates it, and cannot be retrieved later;
- a missing, wrong, rotated or revoked token, or a deactivated user, all give the same `404`;
- the token is never logged (the access log records method and path only, and the server is
  started with uvicorn's own access log off because that one prints query strings);
- responses carry `Referrer-Policy: no-referrer` and `Cache-Control: private, max-age=900`.

Authenticated management endpoints (session or API key):

| Endpoint | Effect |
| --- | --- |
| `GET /api/calendar/feed` | `{enabled, created_at}` |
| `POST /api/calendar/feed` | Create or rotate the token (old URL stops working); returns `token` and `path` (`/api/calendar.ics?token=...`) once |
| `DELETE /api/calendar/feed` | Revoke; the URL answers `404` afterwards |

The web UI exposes these on the Calendar page ("Calendar subscription": enable, copy URL,
generate a new link, disable).

**Format.** One `VEVENT` per unit with a stable `UID` (`unit-<id>@lumtracker`), `DTSTAMP` in
UTC (when the unit was first seen), `SUMMARY` (`Title: Episode 5`, `S2 Episode 3`, films by
title), `DESCRIPTION`, and `TRANSP:TRANSPARENT`. Providers mostly give dates, not times: a
release at exactly 00:00 UTC is emitted as an all-day event (`DTSTART;VALUE=DATE`), anything
else as a UTC timed event (`DTSTART:...Z`, 30 minutes or the unit's duration). Because only
UTC and floating dates are used, no `VTIMEZONE` is needed and the calendar app renders in the
viewer's zone. Text is escaped and lines are folded at 75 octets (`lumtracker.calendar.ical`).

**Caching.** `ETag` (hash of the body) with `If-None-Match` support (`304`), so polling apps
transfer nothing when nothing changed.
