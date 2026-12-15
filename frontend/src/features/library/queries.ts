import { keepPreviousData } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";
import type { ModuleId } from "@/modules/registry";
import type { LibraryParams } from "./params";

/**
 * The one place that decides what a library listing request looks like. The hooks
 * (`useLibraryList`, `useLibraryFranchises`, `useGroupedLibrary`) and the prefetcher both call
 * `listQuery`, so a prefetched entry is always the entry the page will read.
 */

/** Everything library-shaped (lists, groups, stats) lives under this key. */
export const LIBRARY_KEY = ["library"] as const;
export const GROUPS_KEY = ["library", "groups"] as const;

/** Listings are served from cache for a minute; every mutation invalidates them anyway. */
export const LIST_STALE_MS = 60_000;
/** Kept around long enough that revisiting a tab within a few minutes needs no request. */
export const LIST_GC_MS = 10 * 60_000;
/** Tab counts change only through mutations, which invalidate them. */
export const STATS_STALE_MS = 5 * 60_000;

/** The query string every listing endpoint takes. */
export function listQueryParams(p: LibraryParams) {
  return {
    module: p.module,
    media_type: (p.type || undefined) as Schema["MediaType"] | undefined,
    status: p.status || undefined,
    hide_completed: p.hideCompleted && !p.status ? true : undefined,
    genre: p.genre || undefined,
    q: p.q || undefined,
    sort: p.sort,
    descending: p.dir ? p.dir === "desc" : undefined,
    limit: p.pageSize,
    offset: (p.page - 1) * p.pageSize,
  };
}

const cache = {
  staleTime: LIST_STALE_MS,
  gcTime: LIST_GC_MS,
  placeholderData: keepPreviousData,
};

/** Plain listing: `GET /api/library`. */
export function flatQuery(p: LibraryParams) {
  const query = listQueryParams(p);
  return {
    ...cache,
    queryKey: [...LIBRARY_KEY, "list", query] as const,
    queryFn: async () =>
      unwrap(await api.GET("/api/library", { params: { query } })),
  };
}

/** Franchise-grouped listing: `GET /api/library/franchises`. */
export function franchiseQuery(p: LibraryParams) {
  const query = listQueryParams(p);
  return {
    ...cache,
    queryKey: [...LIBRARY_KEY, "franchises", query] as const,
    queryFn: async () =>
      unwrap(await api.GET("/api/library/franchises", { params: { query } })),
  };
}

/** The user's own groups collapsed into cards: `GET /api/groups/library`. */
export function groupsQuery(p: LibraryParams) {
  const query = listQueryParams(p);
  return {
    ...cache,
    queryKey: [...GROUPS_KEY, "library", query] as const,
    queryFn: async () =>
      unwrap(await api.GET("/api/groups/library", { params: { query } })),
  };
}

/** Options of the listing the page shows for `p`; the prefetcher uses this, the hooks the three above. */
export function listQuery(p: LibraryParams) {
  return p.groups ? groupsQuery(p) : p.group ? franchiseQuery(p) : flatQuery(p);
}

/**
 * Cached stats for the status tabs and the type chips. The two facets follow each other:
 * with a media `type` the status counts (and the total) narrow to that type, and with a
 * `status` the per-type counts narrow to that status, so the numbers match the list.
 */
export const statsQuery = (module: ModuleId, type = "", status = "") => ({
  queryKey: [...LIBRARY_KEY, "stats", module, type, status] as const,
  queryFn: async () =>
    unwrap(
      await api.GET("/api/library/stats", {
        params: {
          query: {
            module,
            ...(type ? { type: type as Schema["MediaType"] } : {}),
            ...(status ? { status: status as Schema["LibraryStatus"] } : {}),
          },
        },
      }),
    ),
  staleTime: STATS_STALE_MS,
});
