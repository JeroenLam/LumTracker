# Import / export UI

`/settings/import-export` (the *Import / export* tab of [Settings](ui-settings.md#tabs);
`/import-export` redirects there; `src/pages/ImportExportPage.tsx`, components in
`src/features/portability/`). Backend behaviour is
described in [import-export](import-export.md).

* **Export**: "Download backup" calls `GET /api/export` and saves the response as a file
  (name from `Content-Disposition`).
* **Import wizard** (`ImportWizard`), four steps:
  1. *Source*: MAL XML file, AniList JSON file, AniList username or LumTracker backup. The
     file picker's `accept` list and the hint text follow the choice (`sources.ts`).
  2. *Review*: the dry run from `POST /api/import/preview` as summary counts (entries, already
     known, to fetch, already in library, cannot import) plus collapsible lists of entries that
     cannot be imported (with the reason), entries already in the library with a
     now/import table of the differing fields, and warnings. Continue is disabled when nothing
     could be imported.
  3. *Options*: the conflict policy (skip, overwrite, merge keeping the furthest progress) and
     "skip entries that cannot be matched".
  4. *Import*: `POST /api/import/commit`, then `GET /api/import/jobs/{id}` is polled (every
     second) into a progress bar (`role="progressbar"`) and counters, followed by the final
     report (added, updated, skipped, unmatched, failed, the entries that were not imported,
     warnings). Polling stops when the job is done or failed; the library cache is
     invalidated at that point.
* Preview and commit use `fetch` with `FormData` for files (the typed client does not model
  multipart bodies); the response types come from the generated schema. The file is kept in
  the wizard and re-sent on commit, so nothing is stored on the server between preview and
  commit.
* Errors from the API (invalid file, unknown AniList user, an import already running, ...) are
  shown inline with the backend's message.
