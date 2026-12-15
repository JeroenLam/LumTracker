# Search, media detail and add-by-reference

Three endpoints let a client find works, inspect them and put them in a library. All require
authentication like every other route.

## `GET /api/search?q=&type=&limit=`

Fans the query out to every **enabled** provider in parallel (`lumtracker.search`). With
`type` (`anime`, `manga`, ...) only providers serving that type are asked; without it each
provider is asked once per type it serves. `limit` is 1-50 (default 20).
`module` (`watch`, `read`, `games`) restricts the search to that module's types (providers that serve none of them are not asked or listed; `games` returns an empty result); combined with `type`, a type outside the module is empty. See [Module-scoped APIs](modules.md#module-scoped-apis).

* Each provider call is bounded by `aggregation.provider_timeout`. A provider that fails or
  is slow only changes its own entry in `providers`; the search itself still returns 200.
* `providers[]` reports `status` (`ok`, `failed`, `timed_out`), `count` and, when not ok, an
  `error` message. Unexpected provider bugs are reported as `failed`, never as a 500.
* Sources the user turned off ([sources.md](sources.md)) are skipped, not asked, and listed with
  `status: "disabled"`; when that leaves nothing to ask, `results` is empty and `message`
  explains why (still `200`). The optional `providers=a,b` parameter restricts one request to
  those providers, intersected with the user's choice (unknown names: `422`).
* Results are de-duplicated with the aggregation matcher (title similarity guarded by year
  and format), at most one hit per provider per result. When the database already knows that
  two hits are the same `Media` (through cross-references stored by earlier materialisation),
  they are merged too. Each result lists all `sources` (priority order) and fills a missing
  cover, year or description from lower-priority sources.
* Each result's `title` follows the signed-in user's [title language](titles.md): providers
  return their English/romaji/native titles with each hit (`SearchResult.titles`), they are merged
  across the sources of a result, and the stored titles are used when the work is already known.
  `original_title` is the primary source's own title.
* Each result carries `media_id` (set when LumTracker already has the work), `in_library`
  and `library_entry_id` for the signed-in user.

```json
{"query": "frieren",
 "results": [{"title": "Frieren", "media_type": "anime", "year": 2023,
              "sources": [{"provider": "anilist", "external_id": "154587", ...}],
              "media_id": 7, "in_library": true, "library_entry_id": 3}],
 "providers": [{"provider": "anilist", "status": "ok", "count": 1},
               {"provider": "jikan", "status": "timed_out", "count": 0, "error": "timed out"}]}
```

## `GET /api/media/{id}`

Full detail from the database (`lumtracker.media_api`): titles, genres, tags, credits, images,
external ids, all units, relations (with a summary of the related item) and the user's
`library_entry_id`. `title` is in the user's [title language](titles.md), `original_title` is the
stored one and `titles` lists every stored title with its kind. Units and relations are loaded explicitly (`selectinload`). Unknown id:
404.

## `POST /api/library` with an external reference

Besides `media_id`, the body may carry `provider`, `external_id` and `media_type`. The media is
materialised through `AggregationService.materialize` (fetching and merging provider data),
committed, then added like any other entry. Give **exactly one** form: `media_id`, or all three
reference fields; anything else is 422.

| Situation | Status |
|---|---|
| Added | 201 |
| Provider has no such id | 404 |
| Unknown/disabled provider, or media type unsupported | 422 |
| Provider failed | 502 |
| Provider timed out | 504 |
| Already in the library | 409 |

See [aggregation](aggregation.md) for how materialisation merges data and [library](library.md)
for the entry rules.
