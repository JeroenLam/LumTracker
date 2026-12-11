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
| `LUMTRACKER_LOG_LEVEL` | `INFO` | Root log level |
| `LUMTRACKER_LOG_JSON` | `false` | Emit JSON log lines |
| `LUMTRACKER_HOST` | `0.0.0.0` | Bind address |
| `LUMTRACKER_PORT` | `8000` | Bind port |
