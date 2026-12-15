# LumTracker

A self-hosted tracker for what you watch, read and play. It runs as one Docker container with one
data volume and needs no external services. Provider keys are optional for most sources.

LumTracker is split into three modules that share one account, settings and notification system:

| Module | Contents | Tracks |
|---|---|---|
| **Watch** | anime, movies, series | episodes, films, watch status and ratings |
| **Read** | manga, books | chapters for manga, pages for books |
| **Games** | board games | plays, players and who won |

Board games are not media: they have their own data and their own statistics.

## Features

**Watch**
- Library with per-episode progress, statuses, scores, notes and a quick +1.
- Sources: AniList, Jikan and the official MyAnimeList API (anime), TMDB (movies and series).
- Calendar of what airs this week, a subscribable iCalendar feed, and a "new since your last visit" feed.
- Discover (seasonal, trending, popular and recommendations) and streaming availability by country.
- Integrations with Sonarr, Radarr, Jellyfin and Plex, with two-way progress sync.

**Read**
- Manga: chapter progress. Sources are AniList, MangaDex, Jikan and MyAnimeList, plus MangaUpdates for
  the latest released chapter of a series that is still running.
- Books: page progress ("Page 212 of 480"), a counter with +1, +10 and *Mark finished*.
- Books are searched in Open Library (no key) and Google Books (optional key), with ISBN lookup and
  covers. A book that no provider knows can be added by hand.
- Import Goodreads and StoryGraph CSV exports.
- Stats for books finished, pages read, ratings and the books in progress.

**Games**
- Add a game from a BoardGameGeek search (needs a BGG token) or by hand, and edit or archive it.
- Log a play with players, scores, ranks, winners, duration and location, or a cooperative play
  with one shared outcome.
- A "me" player for you, plus named players that you can rename, merge or archive.
- Statistics: win and loss figures against you, head to head with each player, streaks, and plays
  per month or year.
- Import your BoardGameGeek collection and logged plays (needs the BGG token).

**Shared**
- Notifications by webhook, Discord and ntfy when a new episode or chapter appears.
- Import from MyAnimeList XML, AniList, Goodreads and StoryGraph CSV, and BoardGameGeek. A JSON backup
  exports and restores every module.
- Accounts: local users with sessions and API keys, or trust your reverse proxy.
- Modules can be hidden per user (*Settings > General > Modules*).
- Installable as a web app (PWA), with a mobile layout and themes.
- Extensible: media types are generic; sources and integrations are plugins.

## Quick start (Docker)

```sh
cp .env.example .env     # then set PUID and PGID (`id -u`, `id -g`), TZ and any provider keys
mkdir -p data
docker compose up -d --build
```

Open <http://localhost:8000> and create the admin account. Data lives in `./data`.
Every variable is explained in `.env.example`, and [docs/install.md](docs/install.md) covers the rest:
provider keys, reverse proxy, backups and upgrades.

## Documentation

Start at the [documentation index](docs/index.md), which groups every page by audience. The most
used pages:

| | |
|---|---|
| [Installation](docs/install.md) | compose, provider keys, reverse proxy, backup, upgrade |
| [Configuration](docs/configuration.md) | every setting and environment variable |
| [Modules](docs/modules.md) | Watch, Read and Games, and how they are scoped |
| [Books](docs/books.md) | adding books, page progress, manual books, stats |
| [Games](docs/games.md) | adding games, logging plays, winner rules |
| [Games statistics](docs/games-stats.md) | the definitions behind the games statistics |
| [Stats](docs/stats.md) | the definitions behind the library statistics |
| [Providers](docs/providers/) | Open Library, Google Books, BoardGameGeek, TMDB, MyAnimeList, AniList, MangaDex, MangaUpdates, Jikan |
| [Release notes 0.3.0](docs/release-notes/0.3.0.md) | what changed in 0.3.0 and how to upgrade |
| [Changelog](CHANGELOG.md) | every release |
| [Architecture](docs/architecture.md) | design notes |
| [Contributing](docs/contributing.md) | development setup, adding a provider or integration |

## Repository layout

| Path | Purpose |
|---|---|
| `backend/` | Python (FastAPI) service, tests, tooling config |
| `frontend/` | React + TypeScript UI |
| `docker/` | Container build files |
| `docs/` | Architecture, user and developer documentation |

## Development

Requires Python >= 3.13 and [uv](https://docs.astral.sh/uv/).

```sh
make install     # install dependencies
make check       # lint + typecheck + tests (what CI runs)
make help        # list all targets
```

## License

MIT, see [LICENSE](LICENSE).
