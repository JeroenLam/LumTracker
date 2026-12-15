# Modules

LumTracker is split into modules (sub-applications): **Watch** (anime, movie, series), **Read**
(manga and books; see [books.md](books.md)) and **Games** (board games; not `Media`; data model in [games.md](games.md)). The design decision is in
[architecture.md](architecture.md#modules). This page is the reference for using and extending the
registry. The frontend is split into `/watch`, `/read` and `/games` (see
[frontend.md](frontend.md#modules-routes-and-switcher)); the read APIs take a `module` filter (see
below).

## Backend

`lumtracker.modules`:

| Name | Meaning |
|---|---|
| `MODULES` | tuple of `Module` in display order |
| `ModuleId` | `StrEnum`: `watch`, `read`, `games` |
| `Module` | frozen dataclass: `id`, `label`, `media_types` (strings), `routers`, `scheduler_jobs` |
| `get_module(id)` | the `Module` for a valid id |
| `parse_module(str)` | `ModuleId`, or raises `HTTPException(422)` for an unknown module |
| `module_of(media_type)` | `ModuleId` owning a media type (`MediaType` or string); `ValueError` if none |
| `media_types_of(module)` | tuple of media type strings the module owns |

Media types are listed as strings so a module can name a type (such as `book`) in the same change
that adds it. `tests/test_modules.py` asserts every `MediaType` belongs to exactly one module.

`routers` and `scheduler_jobs` are where a module will declare what it contributes (an
`APIRouter`, and callables that register scheduler jobs). They are empty for now; existing routers
and jobs are still mounted by `main.py`.

### API

- `GET /api/modules`: `[{id, label, media_types, enabled}]` in display order. `enabled` is `false`
  when the caller hid the module.
- `GET` / `PATCH /api/me/preferences` carry `hidden_modules: string[]` (default `[]`). PATCH
  replaces the whole list, omitting it keeps it, unknown ids give 422.

## Module-scoped APIs

The read APIs that list or count media take an optional `module` query parameter (`watch`,
`read` or `games`) so a sub-application only sees its own media types. Without it nothing changes.

| Endpoint | What `module` narrows |
|---|---|
| `GET /api/library`, `/api/library/franchises`, `/api/groups/library` | the listed entries (and `total`) |
| `GET /api/library/stats` | everything: `total`, `by_status`, `by_type`, `units_consumed`, `mean_score`, `minutes_watched` |
| `GET /api/home` | `continue`, `planned`, `upcoming`, `new_since` and `entry_count` |
| `GET /api/calendar`, `GET /api/feed/new` | the units |
| `GET /api/stats` | every figure, `categories` (only the module's types) and the `media_types` counts |
| `GET /api/search`, `GET /api/discover` | the media types asked of providers and returned; providers that serve none of them are not asked or listed |

Rules:

- `module` is validated with `parse_module`: an unknown value is a `422`.
- It combines with `type` / `media_type` by intersection. A type outside the module is not an
  error: the result is empty (zero counts, no items, no providers asked).
- `GET /api/library/stats` keeps the 0.2.0 faceting inside the module: `type` narrows the status
  counts and `total`, `status` narrows `by_type`, neither narrows itself. `by_type` only lists the
  module's types.
- `kind=because` on `GET /api/discover` asks for recommendations of one work: with a `module`
  that does not contain the work's type nothing is asked (empty list, `because` still set).
- `module=games` owns no media types, so every one of these endpoints answers with an empty,
  successful result (never an `IN ()` query).

Backend: the endpoints take `scope: ModuleScope` (one FastAPI dependency in
`lumtracker.modules.scope`, a tuple of `MediaType` or `None` for no module) and pass it to their
service. `narrow(scope, media_type)` combines it with a `type` filter, `in_scope(column, scope)`
is the SQL predicate (`false()` for an empty scope) and `types_in_scope(types, scope)` filters a
provider's capabilities. New module-aware endpoints use these; do not resolve the registry per
endpoint.

## Frontend

`src/modules/`: `MODULES` (id, label, icon, `basePath` `/watch` `/read` `/games`, `mediaTypes`,
`navItems` with paths relative to the base path), `getModule`, `moduleOfMediaType`,
`moduleOfPath`, `mediaTypesOfModule(id)` (the `MEDIA_TYPES` entries of a module: what type chips
offer) and `useModules()` returning `{ modules, enabledModules, isPending, isError }` from
`/api/modules`. While loading or on error all modules count as enabled.
`useSetHiddenModules()` in `features/preferences/api.ts` saves the hidden list.

Routing helpers: `useCurrentModule()` (module of the URL, else the last used one),
`useModulePath()` (prefix a module-relative path), `useDefaultModule()` (where an old URL lands),
`moduleHome(module)` (`/read/home`, what the switcher opens), `switchTarget(module, pathname)`
(the same screen in the target, used by hidden-module redirects), `ModuleRoute`, `ModuleSwitcher`,
`LegacyRedirect`, `MediaRedirect`, the remembered module (`lumtracker_module` in `localStorage`)
and the start page (`lumtracker_start_page`, `useStartPage()`; see below).

URL map:

| `/watch/{home,library,search,discover,calendar,stats,groups,groups/:id,media/:id}` | Watch screens (`home` is the Watch home) |
| `/read/...` | the same screens for Read (manga and books; see [books.md](books.md)); `/read/home` is the Read home |
| `/games/{home,library,players,stats,plays/new,plays/:id/edit,:id}` | the Games screens; `/games/home` is the Games home |
| `/hub` | the hub: one card per enabled module (with fewer than two enabled, the one left) |
| `/`, `/home`, `/library`, `/search`, `/discover`, `/calendar`, `/stats`, `/groups`, `/groups/:id` | redirect to the same path in the last used (else first enabled) module, query and hash kept; `/` is the hub when that is the start page and more than one module is enabled, and `/home` the last module's home |
| `/media/:id` | redirect to the module that owns the media's type |
| `/settings/*`, `/login`, `/setup` | global, unchanged |
| a hidden module's URL | redirect to the first enabled module (same screen) |

## Module homes, hub and global search

Every module opens on its own home (its first navigation entry):

- **Watch home** (`/watch/home`): continue, new since your last visit, coming up this week and
  planned, all restricted to Watch's types (`GET /api/home?module=watch`).
- **Read home** (`/read/home`): *Reading now* (books and manga with their page or chapter
  progress, the next unit and a +1), *Want to read* (planned books and manga, a short list) and
  *Recently finished* (the last completed entries, `GET /api/library?module=read&status=completed`).
  Only Read's types are counted.
- **Games home** (`/games/home`): the counts of games, players and plays, *Log a play* and the
  recent plays with their winners. It has the same page title and layout as the other homes.

**Hub** (`/hub`) shows one card per enabled module, each with a short summary and a link to the
module's home: Watch and Read show their title count, how many are in progress and what is in
progress now (from `GET /api/library/stats` and `GET /api/home`); Games shows the game, player and
play counts and the last play. The data model has no scheduled game nights, so the card shows the
last play rather than a next one. A user with fewer than two enabled modules is sent to the module
that is left.

**Start page.** Settings > General > *Start page* chooses where `/` opens: *Last module* (the
default, the previous behaviour) or *Hub*. The choice is kept in the browser (`localStorage`,
`lumtracker_start_page`), the same way as the last module, so it is not a server preference. It is
only offered when more than one module is visible.

**Global search.** The search box in the shell (header on desktop, top bar on mobile) searches
every enabled module at once and groups the hits by module. Per module, one request is made:
Watch and Read ask their library (`GET /api/library?module=…&q=`) and the providers
(`GET /api/search?module=…`); Games asks the games list (`GET /api/games?q=`) and matches the
players by name. A library title opens its page; a provider title opens its media page when
LumTracker has the work, else the module's search for it. A failing module shows its own error.
Hidden modules are not searched. Keys: `/` focuses the box, Enter opens the first hit, arrow keys
move between results, Escape closes. The search needs two characters and starts after a short
pause in typing.

Backend: none of this needed a new endpoint. The hub and the homes reuse `GET /api/home`,
`GET /api/library` (with `module`), `GET /api/library/stats`, `GET /api/games`,
`GET /api/games/players` and `GET /api/games/plays`.

## Adding a module

1. Add a `ModuleId` member and a `Module` entry to the backend registry; list its media types (if
   any) and extend `tests/test_modules.py`.
2. Add the matching entry (icon, base path, `navItems`) to `frontend/src/modules/registry.ts`, and
   its routes to `frontend/src/routes.tsx`. For a new media type add it to the module's
   `mediaTypes` and to `MEDIA_TYPES`; chips and prefetching follow.
3. Register its routers and scheduler jobs on the `Module`, and mount them from `main.py`.
4. Run `make openapi` if an API changed and document the module here.

The Games module's screens (`/games/home`, `library`, `players`, `stats`, `plays/new`, `:id`) are described in [games.md](games.md#ui); its nav entries are Home, Games, Players, Log play and Stats.
