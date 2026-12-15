# Metadata aggregation

One work (say, *Sousou no Frieren*) exists at several providers under different ids. The
aggregation layer (`lumtracker.aggregation`) turns those into **one** `Media` row.

```
provider A ─┐                         ┌─ titles / genres / tags / credits / images
provider B ─┼─ match ─ merge ─ persist┼─ external ids (one per namespace)
provider C ─┘                         └─ units (episodes/chapters) + relations
```

| Module | Responsibility |
|---|---|
| `matching.py` | Title normalisation and similarity, grouping search hits, plausibility checks |
| `merge.py` | Pure field-level merge of provider data and of unit lists |
| `policy.py` | When stored data is stale (per release status, separate clocks for metadata and units) |
| `images.py` | SSRF-hardened local image cache, see [aggregation-images.md](aggregation-images.md) |
| `service.py` | `AggregationService`: `search`, `materialize`, `refresh` |

## Identifying the same work

1. **Cross-references first.** AniList publishes `idMal`; MangaDex publishes links to AniList/MAL.
   These are exact, so they win.
2. **Fuzzy title fallback** for providers that gave no id. A candidate is accepted only if the
   best title similarity is at least `match_threshold` (default 0.9) **and** year and format
   are compatible **and** the candidate's full title set still matches after fetching it.
   Titles that differ in a numeric marker ("Season 2", "II") are capped well below the
   threshold, so sequels are never merged. Disable with `fuzzy_matching = false`.
3. **Namespaces.** Ids are stored per *namespace*. Jikan's ids are MyAnimeList ids, so Jikan
   data is stored under `mal`. Ids are unique per `(namespace, media_type, id)`: MAL anime #1 and
   MAL manga #1 are different works.

If a local item already owns *any* of the ids found, the new data merges into it instead of
creating a duplicate. If two local items share ids, the oldest is used and a warning is
returned; their rows are never merged automatically.

## Field priority

For each field **group** the first provider in priority order that has a value wins; gaps are
filled from lower-priority providers. Collections (titles, genres, tags, credits, images) are
unioned. `start_date`/`end_date` and `season`/`season_year` come as consistent pairs from one
provider. `is_adult` is true if any source says so.

Groups: `title`, `description`, `status`, `format`, `dates`, `season`, `counts`, `duration`,
`country`, `score`, `units`, `latest_chapter`, `edition`. The default order is each provider's configured
`priority`; `latest_chapter` (the newest released chapter number of a manga, from providers with
`has_latest_chapter`) defaults to MangaUpdates, then MangaDex, unless `field_priority` says
otherwise. It is stored on the media (`latest_chapter`, `latest_chapter_source`,
`latest_chapter_at`) at every metadata and units refresh; a provider that finds nothing leaves the
stored value alone, and a different source reporting a lower number does not replace it. See
[providers/mangaupdates.md](providers/mangaupdates.md).

Books have their own built-in order (`BOOK_FIELD_PRIORITY`, Open Library and Google Books), the
identity rules (shared ISBN or author and title, no year check) and the cover rules (Open
Library's 1x1 placeholder is never cached). See [books.md](books.md#aggregation-one-media-per-work).

```toml
[aggregation]
fuzzy_matching = true
match_threshold = 0.9
provider_timeout = 30          # seconds per provider call (including its retries)
discovery_cache_seconds = 900   # reuse provider discovery lists this long (0 = off), see discovery.md
cache_images = true

[aggregation.field_priority]
description = ["jikan", "anilist"]   # prefer MAL synopses
units       = ["mangadex"]

[aggregation.metadata_ttl_hours]
releasing = 3
[aggregation.units_ttl_hours]
releasing = 0.5
```

## Units (episodes/chapters)

Units from every provider with `has_units` are merged per `(kind, season, number)`, field by
field: AniList's airing dates and Jikan's episode titles end up on the same row. Units are
**never deleted** when a provider drops them, so user progress cannot vanish.

## Titles

Every title the providers return is stored as a `MediaTitle` (romaji, english, native, synonym);
`Media.title` is the main title picked by field priority. Which one a *user* sees is decided at
read time, not here: see [titles.md](titles.md). Aggregation therefore keeps all alternates
(including English ones) even when another title is the main one.

## Staleness

| Release status | Metadata TTL | Units TTL |
|---|---|---|
| releasing | 6 h | 1 h |
| not yet released | 24 h | 12 h |
| hiatus | 72 h | 24 h |
| finished / cancelled | 30 d | 30 d |

`refresh(media_id)` refetches only what is stale: a releasing series updates its episode list
every hour but its synopsis every six. Covers are cached forever and re-downloaded only if the
URL changes.

Staleness is a schedule, not a promise: `refresh(media_id, force=True)` skips it and rebuilds the
item from all providers (including a fuzzy lookup for providers whose id is not known yet), and
`exclude=` names providers not to ask. The provider HTTP caches are separate from this policy;
see "Forced refresh" in [scheduler.md](scheduler.md#forced-refresh-of-source-data-any-signed-in-user).

## Failure model

* `materialize` raises if the **requested** provider fails.
* Any **other** provider failing (error, timeout, not found) becomes an entry in
  `MaterializeResult.warnings`; the item is still created from what is available.
* `search` never fails because one source is down: each provider's status is returned in
  `SearchOutcome.providers`.
* Image download problems are logged, never raised.

## Relations

Relations are stored only when the related work already exists locally. Refreshing one item
therefore never fans out into importing a whole franchise. Relations to works added later are
picked up the next time either side refreshes.

## Using it

```python
service: AggregationService = request.app.state.aggregation
outcome = await service.search("frieren", MediaType.ANIME)
result = await service.materialize(session, "anilist", "154587", MediaType.ANIME)
await session.commit()          # the service flushes but never commits
```
