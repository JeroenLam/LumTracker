# Import and export

`lumtracker.portability` moves a user's library in and out: MyAnimeList XML, AniList (JSON
file or username) and a native JSON backup. Every route requires authentication and is scoped
to the signed-in user; another user's import job answers `404`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/export` | Download the native backup (`lumtracker-YYYY-MM-DD.json`) |
| `POST` | `/api/import/preview` | Dry run: parse and match, write nothing |
| `POST` | `/api/import/commit` | Start importing in the background (`202` + job) |
| `POST` | `/api/import/backup` | Restore an uploaded backup synchronously (no preview, no job) |
| `GET` | `/api/import/jobs/{id}` | Job state, counters and the final report |

Preview and commit take either `multipart/form-data` (`source`, `file`, and for commit
`on_conflict`, `skip_unmatched`) or JSON `{"source": "anilist", "username": "...", ...}`.
`source` is `mal`, `anilist` or `backup`. A file is required for `mal` and `backup`; AniList
takes either a file or a username, not both.

## Formats

### MyAnimeList XML

The anime and manga list exports (`<myanimelist>` with `<anime>`/`<manga>` items). Import
each list separately; a file with both is also accepted.

| MAL field | LumTracker |
| --- | --- |
| `series_animedb_id` / `manga_mangadb_id` | external id `mal` (per media type) |
| `my_status` (text or `1,2,3,4,6`) | status; `my_rewatching`/`my_rereading` = 1 turns *Watching/Reading* into *repeating* |
| `my_score` 0-10 | score 0-100 (`0` = unrated, nothing stored) |
| `my_watched_episodes` / `my_read_chapters` | progress |
| `my_read_volumes` | volume progress (manga) |
| `my_start_date` / `my_finish_date` | dates; `0000-00-00` and partial dates mean "none" |
| `my_comments` | notes |
| `my_times_watched` / `my_times_read` | repeat count |

Safety: the XML is read with `defusedxml`, incrementally. **Any DTD or entity declaration is
rejected** (XXE, billion laughs), so such files fail with `422`.

### AniList

* A JSON file in the shape of a GraphQL `MediaListCollection` response (optionally wrapped in
  `data`), a `{"lists": [...]}` or `{"entries": [...]}` object, or a bare list of entries.
  Custom lists are skipped and entries de-duplicated by media id.
* By username: the public anime and manga lists are read through the AniList provider (the
  shared HTTP client, so its rate limit, retries and timeouts apply). AniList itself
  converts scores to 0-100.

Scores are normalised to 0-100 using the user's score format when the file carries it
(`POINT_100`, `POINT_10_DECIMAL`, `POINT_10`, `POINT_5`, `POINT_3`); without one, values up to
10 are read as a 10-point scale and a warning is added. Both the AniList id and `idMal` are
used for matching. Partial dates are ignored.

### Native backup

```json
{"format": "lumtracker-backup", "version": 1, "exported_at": "...",
 "entries": [{"media": {"media_type": "anime", "title": "...", "format": "tv",
                        "external_ids": [{"provider": "anilist", "media_type": "anime", "external_id": "154587"}]},
              "status": "current", "score": 90, "progress": 7, "progress_volumes": null,
              "repeat_count": 0, "started_on": null, "completed_on": null, "notes": null,
              "completed_units": [{"kind": "episode", "season_number": 0, "number": 1,
                                   "source": "manual", "completed_at": "..."}],
              "season_scores": [{"season_number": 1, "score": 80}]}]}
```

Backups also carry a `groups` array (see [groups.md](groups.md#backup-and-restore)).
Documents with a newer `version` are refused. Restoring is exact: values that are `null` in
the backup clear the field. Consumed units are matched by `(kind, season, number)`; units the
local media does not have are skipped with a warning. `season_scores` (optional, absent in
older backups, which still import) holds the per-season scores: a restore with `overwrite`
makes the entry's season scores exactly the backup's, `merge-newer-progress` only adds seasons
that have no score yet, and `skip` leaves existing entries alone.

### Limits

| Limit | Value |
| --- | --- |
| Upload size (compressed size for `.gz`) | 20 MB (`413`; a `Content-Length` is required, `411`) |
| Decompressed size (`.gz`) | 100 MB (`413`) |
| Entries per import | 20 000 (`413`) |
| JSON request body | 64 KB |

All three file formats accept gzip (`.xml.gz`, `.json.gz`). The limits live in
`portability/limits.py`.

## Matching

Entries are matched by external id only, scoped per media type: `ExternalId` is unique on
`(provider, media_type, external_id)` and the official MAL provider's and Jikan's ids share the
`mal` namespace (so a MAL id matches whatever was stored through either, or through AniList's
`idMal`). When an item's
ids point at different local media the first id wins and a warning is added.

Items not in the database are fetched through `AggregationService.materialize`: MAL ids via
the official `mal` provider when it is configured (a Client ID is set, see
[providers/mal.md](providers/mal.md)) and via Jikan only when it is not, AniList ids via AniList, other namespaces via the provider of the same name; the first
enabled provider that serves the media type is used. If none can, the entry is *unmatched*
with that reason. Entries without a usable id are *unmatched* too.

## Preview report

`POST /api/import/preview` returns `{source, total, matched, to_fetch, unmatched, conflicts,
unchanged, warnings}`. `matched` is everything found locally, `to_fetch` what commit will
download, `conflicts` the matched entries already in the library whose values differ (each
lists `field`, `current`, `incoming`), `unchanged` those that are identical. The preview never
writes and never calls a metadata provider (except reading an AniList user list).

## Commit

Options: `on_conflict` (default `skip`) and `skip_unmatched` (default `true`; when `false`
the commit is refused with `409` if any entry cannot be matched).

| `on_conflict` | Entry already in the library |
| --- | --- |
| `skip` | untouched |
| `overwrite` | incoming values replace the entry (and its per-unit records) |
| `merge-newer-progress` | if the incoming data is further along (progress, then repeat count, then status) it replaces the entry, otherwise only blanks are filled; repeat count and volume progress never go down |

Sources other than a backup never erase data they do not carry (no score in MAL does not
clear your score). Imported counters are clamped to the known unit/volume counts, a
*completed* entry without a counter gets the full count, and an inconsistent completion date
is dropped, each with a warning. For MAL/AniList, units up to the progress counter are also
marked consumed (`source=import`) so later unit tracking stays consistent.

Every entry is its own transaction, processed with bounded concurrency (4). A failing entry
never aborts the import: it ends as `created`, `updated`, `skipped`, `unmatched` (not found at
the provider, no provider) or `failed` (provider error/timeout, unexpected error). Transient
database conflicts are retried. Entries for the same work in one file are serialised so the
media is fetched once.

## Jobs

`POST /api/import/commit` returns `202` with a job:

```json
{"id": "...", "state": "pending|running|done|failed",
 "counters": {"total": 120, "processed": 40, "imported": 35, "skipped": 3, "unmatched": 1, "failed": 1},
 "report": null, "error": null, "created_at": "...", "started_at": "...", "finished_at": null}
```

`processed = imported + skipped + unmatched + failed`. When done, `report` holds the counts
(`created`, `updated`, `skipped`, `unmatched`, `failed`), `problems` (every entry that was not
imported, with outcome and reason) and `warnings`. For an AniList username the list is
fetched inside the job, so errors such as an unknown user end the job as `failed`.

Jobs are asyncio tasks owned by the app (`app.state.imports`), kept in memory, forgotten one
hour after they finish, and owned by the user who started them (`404` for anyone else). A user
can have one active import at a time (`409` otherwise). On shutdown running jobs are cancelled
and awaited; an import interrupted by a restart is simply started again (already imported
entries are skipped or updated according to the policy).
