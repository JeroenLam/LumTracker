# Modules

LumTracker is split into modules (sub-applications): **Watch** (anime, movie, series), **Read**
(manga; books later) and **Games** (board games; not `Media`). The design decision is in
[architecture.md](architecture.md#modules). This page is the reference for using and extending the
registry. Today the registry is groundwork: routes and navigation are unchanged.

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

## Frontend

`src/modules/`: `MODULES` (id, label, icon, `basePath` `/watch` `/read` `/games`, `mediaTypes`,
`navItems`, empty until #70), `getModule`, `moduleOfMediaType`, and `useModules()` returning
`{ modules, enabledModules, isPending, isError }` from `/api/modules`. While loading or on error
all modules count as enabled. `useSetHiddenModules()` in `features/preferences/api.ts` saves the
hidden list.

## Adding a module

1. Add a `ModuleId` member and a `Module` entry to the backend registry; list its media types (if
   any) and extend `tests/test_modules.py`.
2. Add the matching entry (icon, base path) to `frontend/src/modules/registry.ts`.
3. Register its routers and scheduler jobs on the `Module`, and mount them from `main.py`.
4. Run `make openapi` if an API changed and document the module here.
