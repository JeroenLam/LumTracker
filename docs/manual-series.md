# Manual series

A series or anime that no provider lists can be added by hand. The typical case is a fan edit that
keeps adding episodes, such as a fan edit that keeps adding episodes: no provider has it, and the
number of episodes out grows over time. It is an ordinary `Media` (`anime` or `series`) with
**`source = manual`** (`media.source`, `NULL` for everything the providers supplied). Its episodes
are the same kind of rows a provider series has, so progress, the library and the calendar treat it
like any other series.

**Create:** `POST /api/media/manual/series` (signed in; any user, like provider adds and manual
books, since media is shared).

| Field | Rule |
|---|---|
| `title` | required, trimmed, at most 512 characters; a duplicate is refused (see below) |
| `media_type` | `anime` (the default) or `series`. Other types answer `422` |
| `year` | optional, 1 to 9999; stored as `start_date` = 1 January of that year |
| `description` | optional, at most 20 000 characters |
| `cover_url` | optional `http` or `https` URL; cached through the image pipeline (see below) |
| `release_status` | `releasing` (the default), `finished`, `hiatus` or `cancelled`. `not_yet_released` answers `422` |
| `announced_total` | optional integer of 1 or more; stored as `unit_count`. `null` (the default) means the total is unknown |
| `seasons` | optional list of `{number, episodes}`: season numbers 1 to 99, each listed once; episodes 1 to 2000 per season. Default: none |

The answer is `201` with `{id, media_type, title, warnings}`. Add the series to a library with
`POST /api/library` and that `id`, then track progress as for any series.

* **Episodes:** each season listed in `seasons` gets one episode row per episode out, numbered 1 to
  `episodes`. Rows have kind `episode`, no `released_at` (so each one counts as released) and no
  announcement yet, and they record when they were first stored. Specials (season 0) are not
  added this way.
* **Duplicates:** a manual series with the same title (case-insensitive, surrounding spaces ignored)
  and the same media type answers **`409`** with the existing series in `error.details.media_id`,
  and nothing is created. The same title as a series of the other type, or as a provider's
  series, is not a duplicate.
* **Covers:** the URL goes through the image cache with its usual checks. A cover that cannot be
  saved is a **warning** in `warnings`, and the series is created without it. With the cache
  switched off the URL is kept.

## Adding episodes and changing the total

`PATCH /api/media/{id}/manual-series` changes a manual series. Every field is optional, and an
omitted field is left as it is:

| Field | Effect |
|---|---|
| `announced_total` | sets `unit_count`; `null` makes the total unknown again |
| `release_status` | sets the status; `null` and `not_yet_released` answer `422` |
| `seasons` | `{number, episodes}` per season: the episodes out in that season become `episodes`. A season that does not exist yet is created |

* **Episodes are only added.** A count lower than the one stored answers **`422`** ("Episodes cannot
  be removed"), and so does the whole request, other fields included. Rows are never deleted, because
  progress and the released count are attached to them. A count equal to the stored one changes
  nothing.
* The answer is `200` with the media detail (the same as `GET /api/media/{id}`).
* `404` for an unknown media id. `422` when the media is not a manual anime or series (a provider
  series, or a manual book).

**Example.** A releasing series with two seasons of 8 and 21 episodes has 8 + 21 = 29 episodes out,
so the library shows 29 released. A `PATCH` with `{"seasons": [{"number": 2, "episodes": 22}]}` adds
one episode in season 2, and the library then shows 8 + 22 = 30.

## Season names

A season can have a name, such as an arc of a fan edit (a fan edit names its arcs, for example). Names
are stored in `media_season` (migration `0023`), one optional row per named season, keyed by media.
Renaming never changes an episode row.

* **Hand-made series:** `POST /api/media/manual/series` takes an optional `name` per entry of
  `seasons`, and `PATCH /api/media/{id}/manual-series` takes it per entry too. An omitted `name` in a
  `PATCH` leaves the stored name alone; `""` or `null` clears it. Names are trimmed, and a blank name
  stores nothing. A name is at most 256 characters (longer is `422`).
* **Any anime or series** (provider or manual): `PUT /api/media/{id}/season-names` with
  `{"seasons": [{"number": 1, "name": "First Season Name"}]}`. Only the listed seasons change, a blank or
  `null` name clears it, and episodes are never touched. The answer is `200` with the media detail.
  `404` for an unknown media, `422` for any other media type, a season number outside 1 to 99, a name
  over 256 characters, or a season listed twice.
* **Reading names:** the media detail returns `season_names`, a map of season number (as a string in
  JSON) to name, listing only the seasons that have one. The library's per-season rows carry
  `season_name`, the resolved name, or `null` when there is none.
* **Precedence:** a source's own season name wins over the user's name, and the user's name wins over
  "Season N". No provider stores season names yet, so today the user's name is the one shown. The
  "Season N" fallback is for the app to show; the API returns `null` when neither name exists.

## Released counts

The released count (what progress is measured against) comes from the same rules as every other
series: [`library/released.py`](../backend/src/lumtracker/library/released.py). A releasing series
counts its episode rows that are out; a `finished` one counts its announced total when it is known,
else its rows. Nothing about manual series changes those rules. Use `announced_total` for a series
whose total is known in advance, and `seasons` for the episodes that are out now.

## Refresh

A manual series is never refreshed from providers. `POST /api/media/{id}/refresh` answers `409`;
the bulk refresh and the scheduler skip it, and a direct call to the aggregation refresh is a
no-op. Its episodes change only through the `PATCH` above.

## Shared entries

Like manual books, a hand-added series is a shared catalogue entry: **any signed-in user can edit
it**, and every user who has it in a library sees the change. Check the title before adding one, and
note that a duplicate is refused for any user.

## In the app

On **Watch**, the search page shows a *Can't find it?* section for anime and series searches (the
*All* and *Anime* or *Series* tabs; not for movies or books). *Add a series manually* opens the form
prefilled with the search text. Fields: type (anime or series), title, year, status, announced total,
seasons (one line per season: `number`, an optional name, a colon and the episodes out, for example
`1 First Season Name: 8` or `2: 10`), description and cover URL. A season line that is not that shape, a
season number outside 1 to 99, an episode count outside 1 to 2000, a name over 256 characters or a season
listed twice is a field error that names the line, and nothing is sent. A series
with the same title and type as one already in LumTracker offers the existing entry instead. On success
the series page opens with a confirmation; add it to a library from there to track its episodes.

On the page of a hand-made anime or series (`source = manual`) an **Episodes** panel shows each
season's episodes out, the announced total and the status. It sends only what changed: a new total
(blank means unknown), a new status, a new count for a season, a new name for a season, or a new season
(its number, its episodes out and an optional name). Each season has a name field beside its count; a
blank name removes the name. A season whose name changes but whose count does not is sent with its
current count, so no episode is added. Counts only go up; a lower count is refused by the server and its
message is shown.

On the page of every anime or series, a **Season names** editor lists one name field per season (the
seasons with episodes, and any already named). It sends only the names that changed, a blank name as
`null`, to `PUT /api/media/{id}/season-names`, and never changes episodes. A season with a name is labelled
`N Name` (for example `1 First Season Name`) on the media page and in the library; a season without one
is `Season N`, and the specials are always *Specials*.

## Limits

* Episodes are only added by the number of episodes, with no titles, air dates or durations.
* Manual series are anime or series only. Manga and books have their own paths
  ([Books](books.md#manual-books)).
