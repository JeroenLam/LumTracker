# Settings UI

`/settings` (`src/pages/SettingsPage.tsx`; navigation entry *Settings*, visible to everyone) is
the home for per-user settings. The administrator-only [Integrations](ui-integrations.md) page
stays at `/settings/integrations` (the nav entry is matched exactly, so *Settings* is not
highlighted there). Backend: [sources.md](sources.md).

## Sources

One row per provider (`src/features/sources/`): name, media types (plus "discovery"), a status
badge (`On`, `Off for you`, or the reason when the server disabled it, e.g. a missing API key),
an accessible switch (`role="switch"`, labelled "Use <name>") and a **Test** button.

* The switch updates optimistically; if saving fails the previous state is restored and the
  error is shown on the row. Successful changes refetch search and discovery results.
* Globally disabled sources have the switch and Test disabled.
* **Test** shows "Reachable: answered in N ms" or "Not working: <error> (after N ms)" inline;
  a rate-limit or request error appears there too.
* Search and Discover show "N sources turned off - manage" (a link here) in the provider strip
  when sources were skipped; they are not shown as failures.
