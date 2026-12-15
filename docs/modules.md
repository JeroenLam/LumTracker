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
`switchTarget(module, pathname)`, `ModuleRoute`, `ModuleSwitcher`, `LegacyRedirect`,
`MediaRedirect` and the remembered module (`lumtracker_module` in `localStorage`).

URL map:

| URL | Result |
|---|---|
| `/watch/{home,library,search,discover,calendar,stats,groups,groups/:id,media/:id}` | Watch screens |
| `/read/...` | the same screens for Read (manga and books; see [books.md](books.md)) |
| `/games`, `/games/home` | placeholder landing page |
| `/`, `/home`, `/library`, `/search`, `/discover`, `/calendar`, `/stats`, `/groups`, `/groups/:id` | redirect to the same path in the last used (else first enabled) module, query and hash kept |
| `/media/:id` | redirect to the module that owns the media's type |
| `/settings/*`, `/login`, `/setup` | global, unchanged |
| a hidden module's URL | redirect to the first enabled module (same screen) |

## Adding a module

1. Add a `ModuleId` member and a `Module` entry to the backend registry; list its media types (if
   any) and extend `tests/test_modules.py`.
2. Add the matching entry (icon, base path, `navItems`) to `frontend/src/modules/registry.ts`, and
   its routes to `frontend/src/routes.tsx`. For a new media type add it to the module's
   `mediaTypes` and to `MEDIA_TYPES`; chips and prefetching follow.
3. Register its routers and scheduler jobs on the `Module`, and mount them from `main.py`.
4. Run `make openapi` if an API changed and document the module here.

The Games module's screens (`/games/home`, `library`, `players`, `plays/new`, `:id`) are described in [games.md](games.md#ui); its nav entries are Home, Games, Players and Log play.
