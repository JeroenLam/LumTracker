import { useQuery } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";
import { useCurrentModule } from "@/modules/useCurrentModule";

export type DiscoverResponse = Schema["DiscoverOut"];
export type DiscoverKind = Schema["DiscoverKind"];

export interface DiscoverParams {
  kind: DiscoverKind;
  /** Media type filter (trending / popular / seasonal); ignored by `because`. */
  type?: string | null;
  /** `because`: the library entry the recommendations are for. */
  entryId?: number | null;
  /** `because`: or a media id (the media page). */
  mediaId?: number | null;
  limit?: number;
}

/**
 * A discovery list. Results never contain library items; `useAddToLibrary` flips a card to
 * "In library" in this cache, and the next fetch drops it.
 */
export function useDiscover(p: DiscoverParams, enabled = true) {
  const module = useCurrentModule().id;
  const because = p.kind === "because";
  const ready = !because || p.entryId != null || p.mediaId != null;
  return useQuery({
    queryKey: ["discover", module, p.kind, p.type ?? null, p.entryId ?? null, p.mediaId ?? null, p.limit ?? null],
    enabled: enabled && ready,
    queryFn: async ({ signal }) =>
      unwrap(
        await api.GET("/api/discover", {
          params: {
            query: {
              kind: p.kind,
              module,
              type: because ? undefined : ((p.type ?? undefined) as Schema["MediaType"] | undefined),
              entry_id: because ? (p.entryId ?? undefined) : undefined,
              media_id: because && p.entryId == null ? (p.mediaId ?? undefined) : undefined,
              limit: p.limit,
            },
          },
          signal,
        }),
      ),
  });
}

/** Library entries to pick "Because you liked ..." from (most recently updated first). */
export function useLikedCandidates() {
  const module = useCurrentModule().id;
  return useQuery({
    queryKey: ["library", "discover-candidates", module],
    queryFn: async () =>
      unwrap(await api.GET("/api/library", { params: { query: { module, sort: "updated", descending: true, limit: 50 } } })),
  });
}
