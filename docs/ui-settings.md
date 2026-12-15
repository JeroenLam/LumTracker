# Settings UI

`/settings` (navigation entry *Settings*, visible to everyone, highlighted on every tab) is the
home for per-user settings and redirects to `/settings/general`.

## Tabs

A tab bar (`src/features/settings/SettingsLayout.tsx`, a `nav` labelled "Settings sections" that
scrolls sideways on narrow screens; the active tab has `aria-current="page"`) switches between
route-based pages, so every tab can be deep-linked:

| Tab | URL | Content |
| --- | --- | --- |
| General | `/settings/general` | Display, Modules and Streaming |
| Sources | `/settings/sources` | Source switches grouped by media type, and the refresh of source data (below) |
| Automation | `/settings/automation` | [automation rules](automation.md#ui) |
| Import / export | `/settings/import-export` | [backup and import](ui-import-export.md) |
| Integrations | `/settings/integrations` | [connected services](ui-integrations.md), administrators only |

The tabs are listed in `SETTINGS_TABS` (`src/navigation.ts`). Non-admins do not see the
Integrations tab and are redirected to General if they open its URL. The old `/automation` and
`/import-export` URLs redirect to their tabs, keeping query string and hash; the old `#sources`
anchor of General redirects to the Sources tab. Backend: [sources.md](sources.md).

## Display

*Display* (`src/features/preferences/`) has two controls. **Layout** (Auto / Mobile / Desktop) chooses the mobile or desktop layout and is saved at once like the other, see [Mobile mode](frontend.md#mobile-mode). **Title language**: English (default),
Romaji, Native or Provider default, with a one-line explanation of the fallback (English falls
back to romaji, then to the source's title). The choice is saved the moment it changes
(`PATCH /api/me/preferences`), the select updates optimistically and is restored with an error
message if saving fails. A successful save invalidates every cached query, so the library,
search, calendar and the rest refetch in the new language. The media page lists the other titles
under *Also known as*. Backend: [titles.md](titles.md).

## Streaming

*Streaming* (`src/features/streaming/`) has one control, **Region**: the country the media page's
*Where to watch* block is shown for, saved at once (`PATCH /api/me/preferences`). See
[streaming.md](streaming.md).

## Sources

The Sources tab (`src/features/sources/`, `SourcesPage`) lists the providers under one heading
per media type, in the order Anime, Movies, Series, Manga, Books (`SOURCE_GROUPS`); a type with
no sources is not shown. Each row has the name, media types (plus "discovery"), a status badge
(`On`, `Off for you`, or the reason when the server disabled it, e.g. a missing API key), an
accessible switch (`role="switch"`, labelled "Use <name>") and a **Test** button. A source that
serves several types (TMDB: movies and series) has a row under each heading. The switch state is
one per source, taken from the single `GET /api/sources` list and updated by name, so toggling it
in one group updates the other. The Test result and any save error are shown in each row.

* The switch updates optimistically; if saving fails the previous state is restored and the
  error is shown on the row. Successful changes refetch search and discovery results.
* Globally disabled sources have the switch and Test disabled.
* **Test** shows "Reachable: answered in N ms" or "Not working: <error> (after N ms)" inline;
  a rate-limit or request error appears there too.
* Search and Discover show "N sources turned off - manage" (a link here) in the provider strip
  when sources were skipped; they are not shown as failures.

### Refresh source data

Below the source groups, under its own heading (`src/features/refresh/`): re-fetches source data now, ignoring refresh
schedules and provider caches (see [scheduler.md](scheduler.md#forced-refresh-of-source-data-any-signed-in-user)).

* A scope select (default *Manga*; also *Manga without a MangaUpdates chapter*, *Anime*,
  *Movies*, *Series*, *My whole library*) and a **Start refresh** button. The card explains that
  a large library can take minutes (MangaUpdates allows one request per second).
* While a run is active the button and select are disabled and a progress bar with
  processed / total, *Updated*, *Unchanged* and *Failed* counts is shown, polled every 1.5 s.
  The state lives on the server, so leaving the page or reloading shows the run again.
* The result lists the first errors and warnings. A start while another run is active shows the
  server's message ("A source data refresh is already running"); a run started by another user
  disables the button with a note.
* The media page has a matching **Refresh now** button, see [ui-media.md](ui-media.md).
