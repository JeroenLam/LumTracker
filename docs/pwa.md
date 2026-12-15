# Progressive web app

LumTracker is installable and keeps working, read-only, when the connection drops. Everything is
in `frontend/src/pwa/` plus `frontend/public/` (manifest, icons, `sw.js`).

## What you get

- **Installable**: `manifest.webmanifest` (standalone display, start at `/library`, which redirects to the last used module), 192/512 px
  icons, a maskable 512 px icon and an SVG icon (all generated from `icon.svg`; the PNGs are
  committed), and a service worker. Chromium offers installation; a dismissible "Install
  LumTracker" hint appears when the browser fires `beforeinstallprompt`. Dismissal is remembered
  in `localStorage` (`lumtracker.installHint.dismissed`).
- **Theme colour**: `<meta name="theme-color">` for light (`#ffffff`) and dark (`#020617`),
  updated by the theme toggle too. The manifest colour is the brand indigo.
- **Offline shell**: the service worker (`/sw.js`) precaches `/` and the hashed bundles it
  references. Navigations are network-first and fall back to the cached shell; `/assets/*` are
  cache-first (content-hashed); icons and manifest are stale-while-revalidate.
- **Offline library**: the last-loaded library is shown read-only under an "You are offline"
  banner. Status/score editing is disabled; the quick **+1** still works and is queued.
- **Offline +1 queue**: replayed in order when the browser is back online.

The service worker is registered in production builds only (`import.meta.env.PROD`), so
`make dev-frontend` never serves stale modules.

## Privacy: what is stored where

| Data | Where | Notes |
| --- | --- | --- |
| App shell (HTML, JS, CSS, icons) | Service worker Cache Storage | Public, identical for every user |
| **API responses** | **never in the service worker** | `sw.js` ignores `/api/*` entirely |
| Last-loaded library + auth status | `localStorage` `lumtracker.queryCache.v1` | One blob tagged with the user id; only `library` and auth queries; max age 14 days |
| Queued +1 operations | `localStorage` `lumtracker.offlineQueue.v1` | Each op tagged with the user id |

On **sign-out** both blobs are deleted. If the server later reports a different user (or no user)
than the restored blob belongs to, the restored data is purged before it can be shown to that
user, and leftover queue entries of other users are discarded. Library data is only as private
as the browser profile: on a shared device, sign out.

## Offline queue semantics

`frontend/src/pwa/offlineQueue.ts`. Each queued operation stores the **absolute target
progress** (`to`), not "+1", so a replay whose response was lost is idempotent.

- **Ordering**: operations are replayed strictly in the order they were queued.
- **Duplicate protection**: an identical (user, entry, target) operation is not queued twice, and
  concurrent flushes share a single run, so nothing is sent twice.
- **Conflicts**: if the server rejects an operation (4xx other than 408/429, e.g. the entry was
  deleted or the progress exceeds the total) it is dropped and a dismissible red notice names
  the title and the server's reason. The remaining operations continue.
- **Transient failures** (network error, 5xx, 408, 429) stop the replay and keep the rest
  queued; it is retried on the next `online` event and every 15 s while online.
- After a replay (or any reconnect) all queries are refreshed. TanStack's automatic
  refetch-on-reconnect is disabled so it cannot race the replay.

A +1 is queued when the browser reports offline, or when the request fails with a network error
(the app is then treated as offline, with the banner and read-only editing, until the next
`online` event or a successful replay: `navigator.onLine` alone cannot see a dead server).
Only the progress-only quick action is queued; other edits require a connection.

## Serving

`backend/src/lumtracker/static.py` serves the build from the site root: `/sw.js` with
`Cache-Control: no-cache`, `Service-Worker-Allowed: /` and a JavaScript type;
`/manifest.webmanifest` as `application/manifest+json`; `/assets/*` as immutable for a year;
`index.html` and icons revalidated. `/api/*` stays excluded from the SPA fallback.

## Updating

A new build changes the hashed bundle names; navigation is network-first, so the next online
load gets the new `index.html`, and the changed `sw.js` installs a new shell cache and removes
old `lumtracker-*` caches on activation. Bump `VERSION` in `frontend/public/sw.js` when the
caching logic itself changes.
