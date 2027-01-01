# Documentation

LumTracker tracks anime, movies and series (**Watch**), manga and books (**Read**) and board games
(**Games**) in one self-hosted app. Start with the [README](../README.md) for an overview and the
quick start. The pages below are grouped by who they are for. Provider pages that say
*unverified against the live API* were written from hand-written fixtures; see
[release-notes/0.3.0.md](release-notes/0.3.0.md#known-limits).

## Users

Using LumTracker day to day.

**Modules and navigation**

- [Modules](modules.md): Watch, Read and Games, the module switcher, hub and global search.
- [Home page](home.md): the Watch home ("Continue watching"); the other modules have their own homes.
- [Title language](titles.md): which title of a work is shown.
- [Progressive web app](pwa.md): installing LumTracker and what works offline.
- [Settings](ui-settings.md): the General, Sources, Automation, Import / export and Integrations tabs.

**Watch: anime, movies and series**

- [Library](library.md) and [Library UI](ui-library.md): statuses, progress and scores.
- [Media detail UI](ui-media.md): one title, its episodes and its sources.
- [Search](search.md) and [Search UI](ui-search.md): finding works and adding them.
- [Discover](discovery.md) and [Discover UI](ui-discover.md): seasonal, trending and recommended works.
- [Calendar](calendar.md) and [Calendar UI](ui-calendar.md): what airs this week, and the iCalendar feed.
- [Groups](groups.md) and [Franchises](franchise.md): combining seasons, movies and spin-offs.
- [Movies and series](movies-series.md) and [Where to watch](streaming.md).
- [Manual series](manual-series.md): an anime or series no provider lists (a fan edit), with its episodes added by hand.
- [Automation](automation.md): rules that react to a new episode or chapter.
- [Notifications](notifications.md): what is sent when something new appears.
- [Stats](stats.md) and [Stats UI](ui-stats.md): how the figures are computed.
- [Wrapped](wrapped.md): the yearly summary of what you consumed per category and month, and what counts.

**Read: manga and books**

- [Books](books.md): adding a book from search or by hand, page progress, book stats.
- [Manga and books in the library](ui-library.md): the same library screens as Watch, with type chips.

**Games: board games**

- [Games](games.md): adding a game from BoardGameGeek or by hand, logging plays, players and the winner rules.
- [Games statistics](games-stats.md): the win, loss, head-to-head and streak definitions.

**Import and export**

- [Import and export](import-export.md) and [Import / export UI](ui-import-export.md): MyAnimeList,
  AniList, Goodreads, StoryGraph and BoardGameGeek imports, and the JSON backup.

## Self-hosters

Installing, configuring, connecting and running LumTracker.

**Install and run**

- [Installation](install.md): compose, provider keys, reverse proxy, backup and upgrade.
- [Docker](docker.md): the image, user mapping and the read-only filesystem.
- [Configuration](configuration.md): every setting and environment variable.
- [Authentication](auth.md): local accounts, API keys and reverse proxy mode.
- [FAQ](faq.md): common problems.

**Metadata sources and provider keys**

- [TMDB](providers/tmdb.md) (movies and series; needs a key).
- [MyAnimeList](providers/mal.md) (official API; needs a Client ID).
- [BoardGameGeek](providers/bgg.md) (board games; needs a token for search and import).
- [Google Books](providers/googlebooks.md) (books; optional key).
- [Open Library](providers/openlibrary.md) (books; no key).
- [AniList](providers/anilist.md), [Jikan](providers/jikan.md), [MangaDex](providers/mangadex.md) and
  [MangaUpdates](providers/mangaupdates.md) (no key).
- [Sources](sources.md): switching a source off for yourself under *Settings > Sources*, and off for everyone with `enabled = false`.

**Connected services and background jobs**

- [Integrations](integrations.md) and [Integrations UI](ui-integrations.md): connecting services.
- [Sonarr](integrations/sonarr.md), [Radarr](integrations/radarr.md), [Jellyfin](integrations/jellyfin.md)
  and [Plex](integrations/plex.md).
- [Scheduler](scheduler.md): what runs in the background and how often.

**Releases**

- [Release notes 0.3.0](release-notes/0.3.0.md): highlights, upgrade notes and known limits.
- [Changelog](../CHANGELOG.md): every release.

## Developers

Working on LumTracker: the design, the API and the extension points.

**Design and setup**

- [Architecture](architecture.md): modules, the domain model and the design decisions.
- [Contributing](contributing.md): development setup and the checks CI runs.
- [Frontend](frontend.md): the React app, routes and shared components.
- [Releasing](releasing.md): versioning, the release steps and the image tags.

**Data and providers**

- [Aggregation](aggregation.md): merging provider data into one work, and the priority tables.
- [Image cache](aggregation-images.md): how covers are downloaded and kept.
- [Writing a metadata provider](providers.md): the provider contract and the shared HTTP client.
- [Titles](titles.md) and [Groups](groups.md): the title and grouping rules the API applies.
- [Discovery](discovery.md) and [Search](search.md): the API behind the Discover and Search screens.
- [Library API](library.md) and [Stats](stats.md): the library and statistics endpoints.
- [Wrapped](wrapped.md): the `GET /api/wrapped` yearly summary.

**Integrations**

- [Writing an integration](writing-an-integration.md): the connector framework.
- [Tutorial: adding an integration](tutorial-adding-an-integration.md): a Jellyfin connector step by step,
  with the code in [examples/jellyfin_tutorial.py](examples/jellyfin_tutorial.py).
