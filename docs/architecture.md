# Architecture

Living document. Decisions are tracked in the [roadmap epic](https://github.com/JeroenLam/LumTracker/issues/1).

## Stack

| Concern | Choice |
|---|---|
| Backend | Python 3.13+, FastAPI |
| Storage | SQLite (WAL) in `/data`, SQLAlchemy 2 + Alembic |
| Frontend | React + TypeScript + Vite, served by the backend |
| Jobs | In-process scheduler (APScheduler), see [scheduler.md](scheduler.md) |
| Packaging | One Docker image, no external services |

## Principles

1. **Self-contained**: one container, one volume (`/data`).
2. **Media-type agnostic**: anime, manga, movies and series, added by a provider and an enum value (see [movies-series.md](movies-series.md)).
3. **Pluggable sources**: all external data comes through the `MetadataProvider` interface.

## Backend layout & configuration

```
backend/src/lumtracker/
  main.py         create_app() factory + module-level `app` (ASGI: lumtracker.main:app)
  __main__.py     `python -m lumtracker` -> uvicorn with configured host/port
  config.py       pydantic-settings `Settings` (env > <data_dir>/config.toml > defaults)
  logging.py      plain/JSON logging, request-ID context variable
  middleware.py   X-Request-ID propagation, access log, 500 envelope
  errors.py       JSON error envelope for HTTP and validation errors
  api.py          /api/health, /api/version
  static.py       frontend serving with SPA fallback
  db.py           async engine, SQLite pragmas, session dependency, migration runner
  models.py       ORM models (declarative `Base` lives in db.py)
  migrations/     Alembic environment and versioned migration scripts
```

Errors always look like `{"error": {"code", "message", "request_id"}}` (validation errors add `details`).
Unknown `/api/*` paths return a JSON 404, never `index.html`. The frontend is served from `static_dir`
only if it contains `index.html`. OpenAPI docs live at `/api/docs`.

Settings are read from environment variables, then from an optional `<data_dir>/config.toml`
(keys are the lowercase setting names); the environment wins.

| Env var | Default | Description |
|---|---|---|
| `LUMTRACKER_DATA_DIR` | `/data` | Persistent data directory (need not exist at startup) |
| `LUMTRACKER_STATIC_DIR` | `/app/static` | Built frontend directory |
| `LUMTRACKER_DATABASE_URL` | *(sqlite file in data dir)* | Async SQLAlchemy URL override, e.g. `sqlite+aiosqlite:////data/lumtracker.db` |
| `LUMTRACKER_LOG_LEVEL` | `INFO` | Root log level |
| `LUMTRACKER_LOG_JSON` | `false` | Emit JSON log lines |
| `LUMTRACKER_HOST` | `0.0.0.0` | Bind address |
| `LUMTRACKER_PORT` | `8000` | Bind port |
| `LUMTRACKER_SECRET_KEY` | *(generated key file)* | Master key for stored integration credentials, see [integrations.md](integrations.md#credentials) |

## Database

SQLite in `<data_dir>/lumtracker.db`, accessed through SQLAlchemy 2.x (async, `aiosqlite`).

* **Startup**: the app lifespan creates `data_dir`, runs `alembic upgrade head`, then opens the
  engine. A fresh start builds the schema; a restart is a no-op. Migrations run through a
  *sync* SQLite driver in a worker thread, so Alembic never needs its own event loop.
* **Pragmas** (every connection): `foreign_keys=ON`, `journal_mode=WAL`,
  `synchronous=NORMAL`, `busy_timeout=5000`, `cache_size=-20000` (20 MB page cache) and
  `temp_store=MEMORY`. `mmap_size` is left off (unsafe on network file systems).
* **Portability**: SQL stays dialect-neutral (no SQLite-only types/functions) and migrations use
  Alembic *batch mode* so `ALTER` works on SQLite. A constraint naming convention on
  `Base.metadata` gives every constraint a deterministic name.
* **Sessions**: inject with `Depends(lumtracker.db.get_session)`. The caller decides when to
  `commit()`.
* **Timestamps** are stored timezone-aware (UTC).

### Working with migrations

1. Change or add a model in `backend/src/lumtracker/models.py`.
2. Run `make migration m="describe the change"`. This upgrades a throwaway SQLite file to the
   current head, diffs it against the models and writes a new script to
   `backend/src/lumtracker/migrations/versions/`.
3. **Review and edit the generated script** (autogenerate cannot detect renames or data
   migrations), and rename the file to `NNNN_description.py` for readable ordering.
4. Commit model and migration together.

The test `test_models_match_migrations` fails whenever models and migrations drift apart, so a
forgotten migration is caught in CI. Migrations run automatically on startup.

## Domain model

The model is **media-type agnostic**. Anime, manga, movies and series are all `Media` rows
that differ only in `media_type` and in the kind of `MediaUnit` they contain. The enum columns
are plain `VARCHAR` with **no `CHECK` constraint**, so supporting a new type or format is a
Python enum change plus a provider, never a schema migration (see
`test_no_check_constraint_on_enum_columns`).

```mermaid
erDiagram
    USER ||--o{ LIBRARY_ENTRY : tracks
    MEDIA ||--o{ LIBRARY_ENTRY : "tracked as"
    LIBRARY_ENTRY ||--o{ UNIT_PROGRESS : has
    MEDIA_UNIT ||--o{ UNIT_PROGRESS : "marked on"
    MEDIA ||--o{ MEDIA_UNIT : contains
    MEDIA ||--o{ MEDIA_TITLE : "titles/aliases"
    MEDIA ||--o{ EXTERNAL_ID : "known at providers as"
    MEDIA ||--o{ MEDIA_IMAGE : artwork
    MEDIA }o--o{ GENRE : media_genre
    MEDIA ||--o{ MEDIA_TAG : has
    TAG ||--o{ MEDIA_TAG : labels
    MEDIA ||--o{ MEDIA_CREDIT : credits
    CREATOR ||--o{ MEDIA_CREDIT : credited
    MEDIA ||--o{ MEDIA_RELATION : "source of"
    MEDIA ||--o{ MEDIA_RELATION : "target of"

    MEDIA {
        int id PK
        string media_type "anime|manga|movie|series"
        string format
        string release_status
        string title "display title"
        int unit_count
        int volume_count
    }
    MEDIA_UNIT {
        int id PK
        string kind "episode|chapter|volume|movie"
        int season_number "0 = n/a"
        float number "12.5 for extras"
    }
    EXTERNAL_ID {
        string provider "anilist|mal|tmdb|plex..."
        string external_id
    }
    LIBRARY_ENTRY {
        int user_id FK
        string status
        int score "0-100"
        int progress
        int repeat_count
    }
    UNIT_PROGRESS {
        string source "manual|import|jellyfin|plex"
        datetime completed_at
    }
    MEDIA_RELATION {
        string relation_type "sequel|adaptation|..."
    }
```

### Design decisions

| Decision | Why |
|---|---|
| `ExternalId` is `(provider, external_id)` with a free-form `provider` string | One item maps to many sources; new providers and integrations (Sonarr, Plex, ...) need no schema change. The pair is unique, so a remote work resolves to exactly one local item; a local item has at most one id per provider. |
| `MediaUnit.number` is a float; `season_number` defaults to `0` instead of NULL | Specials and extras (`12.5`); and SQLite treats NULLs as distinct, which would defeat the unique constraint. |
| Score stored as an integer 0-100 | One canonical scale; the UI/API converts to 5-star, 10-point, etc. |
| `LibraryEntry.progress` *and* `UnitProgress` | `progress` is the cheap, always-available counter (what you'd show in a list). `UnitProgress` records exactly which units were consumed and by whom, which Jellyfin/Plex sync needs. |
| `LibraryEntry.user_id` from day one; minimal `User` table | Multi-user readiness. Credentials are added by the auth issue (#12). |
| `ON DELETE CASCADE` at the database level | Deleting a media/user removes dependants without loading them. Relies on `PRAGMA foreign_keys=ON`. |
| `MediaRelation` is directed, with `adaptation`/`source` types | Links anime to their source manga. Self-relations are rejected by a `CHECK`. |
| `Media.units` and `.relations` use `lazy="raise"` | They can be large and async sessions cannot lazy-load. Load them explicitly with `selectinload`. Small collections (titles, ids, genres, ...) load eagerly. |
| `UTCDateTime` column type | SQLite drops timezone info; this rejects naive datetimes and always returns aware UTC. |

### Adding a media type

1. Add the member to `MediaType` (and any new `MediaFormat`/`UnitKind` members).
2. Write a `MetadataProvider` that emits it.

No migration is needed. Anything that *does* change columns follows the migration workflow above.

## Authentication

Every route requires authentication unless marked `@public`; see [auth.md](auth.md).

## Title language

Each user chooses which title of a work is shown (default English); the server applies it in
every response that shows a title through one helper, see [titles.md](titles.md).

## Search and media detail

`GET /api/search`, `GET /api/media/{id}` and adding to the library by provider reference are
described in [search.md](search.md).

## Background jobs and events

Refresh jobs and the internal event bus (`new_unit_available`) run inside the web process; see
[scheduler.md](scheduler.md).

## Notifications

Channels subscribe to the event bus; see [notifications.md](notifications.md).

## Automation

Opt-in rules on the same event (notify, ask Sonarr/Radarr to search); see
[automation.md](automation.md).

## Calendar and new-units feed

See [calendar.md](calendar.md).

## Stats

Per-user statistics and yearly recap; see [stats.md](stats.md). Books (page-based media): [books.md](books.md).

## Discovery

Seasonal charts, trending/popular lists and "because you liked X" recommendations from the
providers, minus what the user already tracks; see [discovery.md](discovery.md).

## Sources

Per-user on/off switches for metadata providers and a connection test, honoured by search and
discovery only; see [sources.md](sources.md).

## Performance

* **Constant query counts.** Listings load everything for a page in a fixed number of batched
  queries, never one per row: `GET /api/groups/library` and `GET /api/groups` build all groups
  on the page together (`groups.router._groups_out`: one entry load, one released-unit
  query, one `attach_derived` for every member) and the franchise listing loads part info for
  all franchises at once. `tests/test_query_count.py` counts SQL statements with a
  `before_cursor_execute` listener and fails if a listing grows with the number of groups or
  franchises (or exceeds a fixed ceiling). Keep new listing endpoints batched the same way.
* **Compression.** JSON and other text responses over 1 KB are gzipped (`GZipMiddleware`,
  level 5, `Vary: Accept-Encoding`). Images and event streams are left alone.
* **Cache headers** (frontend, `static.py`): content-hashed `/assets/*` are
  `public, max-age=31536000, immutable`; `index.html`, `sw.js`, the manifest and icons are
  `no-cache` (revalidated).

## Franchises

Related works grouped into franchises on read; see [franchise.md](franchise.md).

## Groups

User-defined, stored groups of library entries; see [groups.md](groups.md).

## Import / export

MAL XML, AniList and native JSON backups with a dry-run preview and background import
jobs; see [import-export.md](import-export.md).

## Movies and series

TMDB-backed `movie` and `series` types with no schema change; see
[movies-series.md](movies-series.md) and [providers/tmdb.md](providers/tmdb.md).

## Integrations

Connectors to external systems (Sonarr, Radarr, Jellyfin, Plex) share one framework: encrypted
credentials, a sync engine with conflict policies, a sync log and a webhook receiver. See
[integrations.md](integrations.md) (using it) and
[writing-an-integration.md](writing-an-integration.md) (extending it). Shipped connectors:
[Sonarr](integrations/sonarr.md) and [Radarr](integrations/radarr.md) (shared Servarr code in
`integrations/connectors/_arr.py`).
[Jellyfin](integrations/jellyfin.md) and [Plex](integrations/plex.md) (shared matching and
watch-state logic in `integrations/mediaserver.py`).

## Modules

*Decision record for the Watch / Read / Games split (#67, #68). Details and the how-to: [modules.md](modules.md).*

**Decision.** LumTracker is one app made of three sub-applications, called *modules*: **Watch**
(anime, movies, series), **Read** (manga, later books) and **Games** (board games). Each module
owns its navigation section, home, library, search and stats. Shared across modules: auth and
users, settings, notifications, the scheduler, the PWA, themes and mobile mode.

**Games are not Media.** Watch and Read keep using `Media`, `LibraryEntry` and the provider
framework (books are a new `MediaType`). Games get their own tables and routers; nothing in the
`MediaType` enum or the library code knows about them. A module may therefore own zero media types.

**Registry.** `lumtracker/modules/registry.py` lists the modules (id, label, owned media types by
string, and slots for routers and scheduler jobs). Every `MediaType` belongs to exactly one module
(enforced by a test); unknown module ids from URLs, queries or bodies are rejected with 422.
`GET /api/modules` returns the registry with a per-user `enabled` flag. The frontend mirrors it in
`src/modules/` (icon, base path, nav items) and `useModules()`.

**URLs.** `/watch/...`, `/read/...`, `/games/...`. Today's routes (`/library`, `/search`, ...)
are redirects into the last used (else first enabled) module, and `/media/:id` goes to the module
that owns the media's type, so bookmarks keep working. Settings and other shared pages stay at the
top level. See [frontend.md](frontend.md#modules-routes-and-switcher).

**Hiding a module.** The `hidden_modules` user preference (`PATCH /api/me/preferences`, default
empty, so new modules are on) hides a module from that user's navigation and module switcher. Data
is never deleted; hiding is reversible. The API stays reachable, only the UI hides it.

**Adding a module.** Add it to the backend registry and the frontend registry, give it a base path,
routes, nav items and (if it owns Media) media types, and extend the registry test. See
[modules.md](modules.md).

## Frontend

A single-page React app served by the backend; see [frontend.md](frontend.md).
