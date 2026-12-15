# LumTracker

A self-hosted, self-contained **anime & manga tracker** (movies and series too) that runs in a
single Docker container: one image, one volume, no external services.

## Features

- **Library:** per-episode/chapter/volume progress, statuses, ratings, notes, quick +1.
- **Sources:** AniList, MangaDex, Jikan, MangaUpdates (latest released chapter, no key) and the official MyAnimeList API (needs a Client ID) for anime and manga, TMDB for movies
  and series, Google Books and Open Library (no key) for books, merged into one entry per work.
- **Calendar and feed:** what airs this week and what is new since your last visit.
- **Notifications:** webhook, Discord and ntfy when a new episode or chapter appears.
- **Import/export:** MyAnimeList XML, AniList, JSON backup.
- **Integrations:** Sonarr, Radarr, Jellyfin and Plex, two-way progress sync and "play in" links.
- **Accounts:** local users with sessions and API keys, or trust your reverse proxy.
- **Extensible:** media types are generic; sources and integrations are plugins.

## Quick start (Docker)

```sh
mkdir -p data
PUID=$(id -u) PGID=$(id -g) docker compose up -d --build
```

Open <http://localhost:8000> and create the admin account. Data lives in `./data`.

## Documentation

| | |
|---|---|
| [Installation](docs/install.md) | compose, reverse proxy, backup, upgrade |
| [Configuration](docs/configuration.md) | every setting and environment variable |
| [FAQ](docs/faq.md) | common problems |
| [Home page](docs/home.md) | the "Continue watching" landing page |
| [Settings](docs/ui-settings.md) | settings tabs: general, automation, import / export, integrations |
| [Library groups](docs/groups.md) | combine seasons, movies and spin-offs into one series |
| [Providers](docs/providers.md), [MangaUpdates](docs/providers/mangaupdates.md), [Integrations](docs/integrations.md) | sources and connected services |
| [Where to watch](docs/streaming.md) | streaming availability by country (TMDB / JustWatch) |
| [Contributing](docs/contributing.md) | development, adding a provider or integration |
| [Integration tutorial](docs/tutorial-adding-an-integration.md) | build a Jellyfin connector step by step |
| [Architecture](docs/architecture.md) | design notes |
| [Modules](docs/modules.md) | the Watch, Read and Games sub-applications |
| [Games](docs/games.md) | board games data model and play rules |
| [Games statistics](docs/games-stats.md) | `GET /api/games/stats`: win rates, head to head, definitions |

## Repository layout

| Path | Purpose |
|---|---|
| `backend/` | Python (FastAPI) service, tests, tooling config |
| `frontend/` | React + TypeScript UI |
| `docker/` | Container build files |
| `docs/` | Architecture and user/developer docs |

## Development

Requires Python >= 3.13 and [uv](https://docs.astral.sh/uv/).

```sh
make install     # install dependencies
make check       # lint + typecheck + tests (what CI runs)
make help        # list all targets
```

## License

MIT, see [LICENSE](LICENSE).
