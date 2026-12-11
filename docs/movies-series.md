# Movies and series

`movie` and `series` were added without a schema change: the `MediaType` values already existed,
enum columns are plain strings, and TMDB ([providers/tmdb.md](providers/tmdb.md)) supplies the data.
No migration was added; existing anime/manga data is untouched.

## How each part treats the new types

* **Search**: `GET /api/search?type=movie|series` asks the enabled providers that declare the type
  (only TMDB today). Without a key TMDB is disabled and the tabs simply return nothing.
* **Aggregation**: a movie is one `MediaUnit(kind=movie, number=1)`; a series has `episode` units with
  `season_number`. Cross-references `imdb`/`tvdb` are stored as external ids.
* **Refresh policy**: by release status as usual (running series: units hourly, metadata 6 h; films are
  `finished` once released, so refresh monthly, or daily while upcoming).
* **Library**: a movie has `unit_count` 1, progress 0/1; reaching 1 completes it and marks its unit
  (and un-marking clears it). A running series has no total, so it is never auto-completed.
* **Calendar**: units with a `released_at` appear: episodes and film release dates.
* **Scheduler**: the first unit fetch is stamped as back catalogue, so a film never announces. A series
  announces episodes that appear later (new season, newly listed episode), exactly once.
* **Backup**: entries carry `media_type` and external ids (`tmdb`, `imdb`, `tvdb`) and restore by TMDB id.
* **UI**: `MEDIA_TYPES` gains `movie` (single unit: "Watched"/"Not watched", a "Watched" button instead
  of +1, a checkbox in the library panel) and `series` (episodes, grouped by season).

## Model gaps found

1. **Single-unit progress**: setting a film's progress (directly, on creation or by completing it) did
   not mark its unit, so the unit list showed it unwatched. Fixed: `library.service.sync_single_unit`.
2. **Credit roles**: `CreditRole` had no actor/writer/creator. Added `actor`, `writer`, `creator`
   (string-stored enum values, no migration).
3. **Provider auth errors and secrets**: the HTTP client had no notion of secret query parameters.
   Added `default_params`, `secrets` (scrubbing) and `auth_error` (401 mapping).
4. **Missing-key message** now names the config key and environment variable.
5. **UI**: "Mark up to here" in a season group only marked that season; it now includes earlier seasons.
   Calendar entries show the season (`S2 Episode 3`) and films no number.

Known limitations: the per-unit API `through_number` ignores seasons (the UI uses unit ids for
seasoned groups); counter-based imports (MAL/AniList) never involve these types; movie collections
and series relations are not imported; TVDB as a metadata source is not implemented.
