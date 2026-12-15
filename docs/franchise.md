# Franchises

A *franchise* groups seasons, sequels, side stories and adaptations of one work. Code lives in
`backend/src/lumtracker/franchise/`. Nothing is stored: franchises are computed on every read
from the `media_relation` table, so there is no migration and no grouping to go stale when
relations are refreshed or a work is deleted.

As described in [aggregation.md](aggregation.md), a relation is stored only when the related
work already exists locally, so a franchise only contains works LumTracker has materialised.

## Which relations define a franchise

Edges (in either direction) of these kinds connect works: `sequel`, `prequel`, `side_story`,
`parent_story`, `spin_off`, `alternative`, `summary`, `adaptation`, `source`. A franchise is a
connected component of that graph, so an anime and the manga it adapts share a franchise.

`character` (a character appearing in another work) and `other` (a provider catch-all) are
**not** used: they link otherwise unrelated works (crossovers) and would merge distinct
franchises into one giant group. The list is `FRANCHISE_RELATIONS` in `service.py`.

## Movies (TMDB collections)

Movie sequels group through TMDB collections: the [TMDB provider](providers/tmdb.md) turns the
ordered parts of a movie's collection (by release date, undated last) into `sequel`/`prequel`
relations, e.g. the Matrix or Captain America films. Series have no equivalent and are not
grouped by TMDB.

Movies added before this existed have no relations stored. They get them on the next metadata
refresh of each movie, or immediately with the forced refresh (`POST /api/library/refresh` with
scope `movie` or `all`, see [scheduler.md](scheduler.md)); no migration is needed. Because relations
are stored only between movies that exist locally, a franchise appears once two parts of a
collection are in the database, whichever order they were added in, and repeated refreshes do not
duplicate anything.

## Order

`order_parts` sorts a franchise deterministically:

1. `sequel` / `prequel` edges are "comes before" constraints (source `sequel` target: source
   first; source `prequel` target: target first), applied as a topological sort.
2. Whenever several parts are available the earliest `start_date` wins, works without a date
   come last, ties go to the lowest id. Other relations (side story, adaptation, ...) do not
   constrain order, so they slot in by date.
3. A cycle (inconsistent provider data) is broken by emitting the best remaining part, so
   every part appears exactly once and the result never depends on row order.

## Size cap

A single franchise is limited to `MAX_FRANCHISE_SIZE` (100) works. For larger components the
response contains the 100 works nearest (by relation hops, ids ascending) to the requested
work, `truncated` is `true` and `size` reports the real number. The cap protects the media page
from pathological relation data; the grouped library is not capped (a group never holds more
entries than the user's library) but its `size` is the full component size.

All franchise relation edges (two integers and a kind each) are loaded in one query and the
graph is walked in memory. That is cheap for a personal instance (tens of thousands of edges).

## API

### `GET /api/media/{id}/franchise`

All parts in order: `position`, `media` (summary), `is_current`, and `library`, the signed-in
user's `entry_id`, `status`, `score`, `progress` and `progress_volumes` for that part
(`null` when not tracked). Other users' progress is never returned. Also `title` (first part),
`size`, `truncated` and `completed_parts`. A work without relations is a franchise of one.
`404` for an unknown media id.

### `GET /api/library/franchises`

The library grouped by franchise. Same filters and sort keys as `GET /api/library`
(`media_type`, `status`, `genre`, `q`, `sort`, `descending`); `limit`/`offset` count **groups**.
Each group has `key` (smallest media id of the franchise), `title`, `size` (works in the
franchise, tracked or not) and `entries` (the user's entries in franchise order, which uses the
whole component so an untracked middle part still orders its neighbours). A group appears at
the position of its first matching entry in the plain listing. Works with no relations are
groups of one. `GET /api/library` is unchanged.

Franchises are automatic. To combine entries by hand (and order and label them yourself) use
[library groups](groups.md); *Suggest from franchise* there pre-fills a group from this
franchise.

See [ui-library.md](ui-library.md) and [ui-media.md](ui-media.md) for the UI.
