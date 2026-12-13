# Scheduler and events

LumTracker runs background jobs **inside the web process** with
[APScheduler](https://apscheduler.readthedocs.io/) 3.x (`AsyncIOScheduler`). There is no
Redis, broker or worker container. The code lives in `lumtracker.scheduler`.

## Jobs

| Job | Default interval | What it does |
|---|---|---|
| `refresh_airing` | 30 min | For every item in *any* library that is releasing, on hiatus or not yet released: `AggregationService.refresh`, then announce new units. |
| `detect_new_units` | 15 min | Database-only sweep: announces units that on-demand refreshes (for example a user opening a page) stored since the last sweep, and reopens `completed` library entries that have fewer consumed units than units out ([library rules](library.md#coherence-rules)); it emits no extra events. `refresh_airing` / `refresh_stale` do the same for the item they just refreshed. |
| `refresh_stale` | 24 h | Refreshes tracked finished/cancelled items once the (30 day) metadata TTL expires. |
| `run_integrations` | 1 min | Ticks every minute and runs the [integration](integrations.md#scheduling) instances whose own interval has elapsed. Instance failures are recorded in the instance sync log, not as errors of this job. |

What counts as stale is decided by the [refresh policy](aggregation.md#staleness), not by the
job interval: a releasing series gets its episode list refetched at most hourly and its
synopsis every six hours, however often `refresh_airing` runs. Running a job twice in a row
therefore does no extra provider calls (**idempotent**). The same refresh also reads the latest
released chapter of a manga from MangaUpdates (else MangaDex) at the units clock, so there is no
separate job; the provider keeps to one request per second and caches for 30 minutes
([providers/mangaupdates.md](providers/mangaupdates.md)).

Each item is refreshed in its own transaction. One item failing (provider down, item gone)
is recorded in the job's `last_error` and the run is marked `failed`, but the remaining items
are still processed and the scheduler keeps running.

### Never concurrent

A job never overlaps itself: APScheduler runs with `max_instances=1` and `coalesce=True`
(missed ticks collapse into one), and a per-job guard also covers manual runs. A scheduled
tick that arrives during a manual run is skipped; a second manual run is rejected with `409`.

## State and restarts

The `job_state` table (one row per job) holds `last_started_at`, `last_finished_at`,
`last_status` (`running`, `success`, `failed`), `last_error`, `last_summary` and run, success
and failure counters.

* On startup a job that **finished less than one interval ago** is scheduled for
  `last_finished_at + interval`, so restarting (or crash-looping) never repeats work. Other
  jobs first run after `startup_delay_seconds`, which spreads load after boot.
* A job still marked `running` at startup was killed midway; it is recorded as `failed`
  ("interrupted") and counts as due.
* On shutdown running jobs are cancelled and recorded as interrupted.

## Events

`lumtracker.scheduler.events.EventBus` is a small in-process async pub/sub available as
`app.state.events`. Handlers subscribe to an event type; a handler that raises is logged and
does not affect the publisher or other handlers.

```python
async def notify(event: NewUnitAvailable) -> None: ...

unsubscribe = app.state.events.subscribe(NewUnitAvailable, notify)
```

### `NewUnitAvailable`

| Field | Meaning |
|---|---|
| `media_id`, `media_type`, `title` | The media item |
| `kind` | `UnitKind` of the new units (`episode`, `chapter`, ...) |
| `unit_ids` | `MediaUnit.id`s, ordered by season then number |
| `numbers` | Parallel to `unit_ids` |
| `season_numbers` | Parallel to `unit_ids`; `0` for units outside a season (may be empty for producers that do not know) |
| `detected_at` | When the scheduler decided the units were news |

One event is emitted per media item and unit kind per detection, so several chapters found
together arrive as one event.

### Exactly-once guarantee

`media_unit.announced_at` records that a unit's "is this news?" question has been settled, and
`media_unit.first_seen_at` records when it was first stored. Detection runs inside a
transaction: it stamps `announced_at` and commits, and only then publishes. Consequently:

* A unit is announced **at most once**, however often refreshes repeat or the process restarts.
* The **first import** of an item stamps its existing catalogue as announced; adding a
  60-episode series never produces 60 events. The same holds for rows that existed when the
  scheduler was introduced (migration 0006).
* Only units that first appeared **after** someone started tracking the item are news; units
  stored while nobody tracked it are stamped silently when it is later added to a library.
* Delivery is in-process and best effort: if the process dies between the commit and the
  publish, that event is lost rather than duplicated.

## Configuration

```toml
[scheduler]
enabled = true                       # false: no automatic runs, manual runs still work
startup_delay_seconds = 30
refresh_airing_interval_minutes = 30
detect_new_units_interval_minutes = 15
refresh_stale_interval_hours = 24
```

Environment form: `LUMTRACKER_SCHEDULER__ENABLED=false`,
`LUMTRACKER_SCHEDULER__REFRESH_AIRING_INTERVAL_MINUTES=10`. The test suite disables the
scheduler by default and drives jobs explicitly with fake providers and a fake clock.

## API (administrators only)

| Endpoint | Description |
|---|---|
| `GET /api/scheduler/jobs` | Every job: interval, `running`, `next_run_at` (null when scheduling is disabled), last-run fields and counters |
| `POST /api/scheduler/jobs/{name}/run` | Start the job now in the background (`202` with the job; poll `GET` for the outcome). `404` unknown job, `409` already running |

## Forced refresh of source data (any signed-in user)

The jobs above respect the refresh policy (TTLs, per release status) and the providers' HTTP
caches (10 minutes to 24 hours). After an upgrade, or when something looks stale, a user can
force a refresh of their own library from *Settings > Sources > Refresh source data*:

* **Forced** means `AggregationService.refresh(force=True)` for every item: a full metadata,
  units and latest-chapter rebuild that also looks up provider ids the item does not have yet
  (this is how existing manga pick up a MangaUpdates id), **and** every provider HTTP response of
  the run is re-fetched even when it is cached and fresh (`bypass_caches()` in
  `providers/client.py`, a task-local flag: normal traffic keeps using the caches, and the fresh
  responses repopulate them).
* **Scope** (`scope`, default `manga`): `all`, one media type (`anime`, `manga`, `movie`,
  `series`), or `needs_update` = manga whose latest chapter is missing or does not come from
  MangaUpdates. Only items in the caller's own library are covered.
* **Per-user source toggles** apply: the caller's disabled sources are not asked. Items are
  refreshed one after another, each in its own transaction, so the providers' rate limits
  (MangaUpdates: one request per second) hold and a failing item (counted in `failed`, first five
  messages kept) never aborts the run. Warnings (a source that did not answer for an item) are
  collected the same way.
* **No notifications.** Units the run stores are stamped as announced at once, so refreshing an
  existing library never fires `new_unit_available`. Units that were already waiting for their
  announcement before the run stay for the regular `detect_new_units` sweep.
* **One run at a time** for the whole installation (providers are shared). The run is an
  in-memory `asyncio` task like the import jobs (`refresh/jobs.py`); finished runs are forgotten
  after an hour and a restart ends a run in progress.

| Endpoint | Description |
|---|---|
| `POST /api/library/refresh` | Body `{"scope": "manga"}`. `202` with the job, `409` while a run is active (also another user's) |
| `GET /api/library/refresh` | `{"running": bool, "job": ...}`: the caller's latest run with `state` (`pending`/`running`/`done`/`failed`), `total`, `processed`, `updated` (something changed), `unchanged`, `failed`, `errors`, `warnings`, `more_warnings`, `error` and timestamps. `running` is true while anyone's run is active |
| `POST /api/media/{id}/refresh` | The same forced path for one item, synchronously; returns the media detail. `404` unknown id, `502` when no source could supply it |
