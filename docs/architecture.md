# Architecture

Living document. Decisions are tracked in the [roadmap epic](https://github.com/JeroenLam/LumTracker/issues/1).

## Stack

| Concern | Choice |
|---|---|
| Backend | Python 3.12+, FastAPI |
| Storage | SQLite (WAL) in `/data`, SQLAlchemy 2 + Alembic |
| Frontend | React + TypeScript + Vite, served by the backend |
| Jobs | In-process scheduler |
| Packaging | One Docker image, no external services |

## Principles

1. **Self-contained**: one container, one volume (`/data`).
2. **Media-type agnostic**: anime/manga today; movies/series later by adding a provider and an enum value.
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

## Database

SQLite in `<data_dir>/lumtracker.db`, accessed through SQLAlchemy 2.x (async, `aiosqlite`).

* **Startup**: the app lifespan creates `data_dir`, runs `alembic upgrade head`, then opens the
  engine. A fresh start builds the schema; a restart is a no-op. Migrations run through a
  *sync* SQLite driver in a worker thread, so Alembic never needs its own event loop.
* **Pragmas** (every connection): `foreign_keys=ON`, `journal_mode=WAL`,
  `synchronous=NORMAL`, `busy_timeout=5000`.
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
