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
