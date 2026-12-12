import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";
import type { Preferences } from "@/features/preferences/api";

export type Watch = Schema["WatchOut"];
export type WatchProvider = Schema["WatchProviderOut"];
export type Region = Schema["RegionOut"];

/** Where to watch one title in the user's saved region (the server picks it). */
export function useWatch(mediaId: number) {
  return useQuery({
    queryKey: ["watch", mediaId],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/media/{media_id}/watch", {
          params: { path: { media_id: mediaId } },
        }),
      ),
    enabled: Number.isInteger(mediaId) && mediaId > 0,
  });
}

/** The regions that can be chosen; static for the lifetime of the server. */
export function useWatchRegions() {
  return useQuery({
    queryKey: ["watch-regions"],
    queryFn: async () => unwrap(await api.GET("/api/watch/regions")),
    staleTime: Infinity,
  });
}

/** Save (or with `null` clear) the streaming region, then refresh everything that depends on it. */
export function useSetWatchRegion() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (watch_region: string | null) =>
      unwrap(
        await api.PATCH("/api/me/preferences", { body: { watch_region } }),
      ),
    onSuccess: (prefs: Preferences) => {
      client.setQueryData(["preferences"], prefs);
      void client.invalidateQueries({ queryKey: ["watch"] });
    },
  });
}
