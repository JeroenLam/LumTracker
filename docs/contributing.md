# Contributing

## Setup

Requires Python 3.13+, [uv](https://docs.astral.sh/uv/) and Node 22+.

```sh
make install            # backend dependencies
make frontend-install   # frontend dependencies
make check              # ruff, strict mypy, pytest with a 90% coverage floor
make frontend-check     # eslint, tsc, vitest, production build
```

`make dev-frontend` runs the Vite dev server against a backend on port 8000. After changing
an API route or schema run `make openapi`; it regenerates `frontend/openapi.json` and the
typed client, and a backend test fails if they are stale.

## Workflow

* One branch per issue, small commits with clear messages, tests and docs with the change.
* Database changes need an Alembic migration (`make migration m="message"`); review and
  keep it self-contained (no imports from application code).
* Add a line to `CHANGELOG.md` under *Unreleased*.
* CI (`.github/workflows/ci.yml`) runs the same checks plus a Docker smoke test; see
  [releasing.md](releasing.md).

## Extending LumTracker

| I want to... | Read |
|---|---|
| add a metadata source | [providers.md](providers.md) |
| add a connector for another service | [step-by-step tutorial](tutorial-adding-an-integration.md), then the [reference](writing-an-integration.md) |
| add a media type | [movies-series.md](movies-series.md): a config entry in the frontend and a provider; media types are plain strings, so no migration |
| understand the layout | [architecture.md](architecture.md) |
| add an API endpoint | [auth.md](auth.md#adding-an-endpoint) (endpoints are protected by default) |

## Testing conventions

* No test touches the network. Providers and connectors are tested against recorded or
  hand-written fixtures through shared contract tests.
* The frontend mock (`frontend/src/test/utils.tsx`) fails on any unmocked request.
* Never log credentials; tests assert that secrets are scrubbed.
