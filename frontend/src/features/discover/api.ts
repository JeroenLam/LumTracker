import { useQuery } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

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
  const because = p.kind === "because";
  const ready = !because || p.entryId != null || p.mediaId != null;
  return useQuery({
    queryKey: ["discover", p.kind, p.type ?? null, p.entryId ?? null, p.mediaId ?? null, p.limit ?? null],
    enabled: enabled && ready,
    queryFn: async ({ signal }) =>
      unwrap(
        await api.GET("/api/discover", {
          params: {
            query: {
              kind: p.kind,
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
  return useQuery({
    queryKey: ["library", "discover-candidates"],
    queryFn: async () =>
      unwrap(await api.GET("/api/library", { params: { query: { sort: "updated", descending: true, limit: 50 } } })),
  });
}
