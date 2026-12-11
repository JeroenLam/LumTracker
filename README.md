# LumTracker

A self-hosted, self-contained **anime & manga tracker** that runs in a single Docker container.

- Pluggable metadata sources (AniList, MangaDex, Jikan/MAL, ...)
- Media-type-agnostic design, so movies and series can be added later
- Planned integrations: Sonarr, Radarr, Jellyfin, Plex

See the [roadmap epic](https://github.com/JeroenLam/LumTracker/issues/1) for the plan and
[docs/architecture.md](docs/architecture.md) for design notes.

## Quick start (Docker)

```sh
mkdir -p data
PUID=$(id -u) PGID=$(id -g) docker compose up -d --build
```

Then open <http://localhost:8000>. Data lives in `./data`. See
[docs/docker.md](docs/docker.md) for configuration, upgrades and backups.

## Repository layout

| Path | Purpose |
|---|---|
| `backend/` | Python (FastAPI) service, tests, tooling config |
| `frontend/` | React + TypeScript UI (scaffolded later) |
| `docker/` | Container build files |
| `docs/` | Architecture and user/developer docs |

## Development

Requires Python >= 3.12 and [uv](https://docs.astral.sh/uv/).

```sh
make install     # install dependencies
make check       # lint + typecheck + tests (what CI runs)
make help        # list all targets
```

## License

MIT, see [LICENSE](LICENSE).
