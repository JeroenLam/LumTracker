import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type RefreshScope = Schema["RefreshScope"];
export type RefreshJob = Schema["RefreshJobOut"];
export type RefreshStatus = Schema["RefreshStatus"];

const KEY = ["refresh-status"] as const;

/**
 * The latest refresh run and whether one is in progress. Polls while running, so the card picks
 * a run up again after navigating away or reloading the page.
 */
export function useRefreshStatus(pollMs = 1500) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: KEY,
    queryFn: async () => {
      const status = unwrap(await api.GET("/api/library/refresh"));
      if (!status.running) {
        // Whatever the run changed is on screen elsewhere: refetch it.
        void qc.invalidateQueries({ queryKey: ["library"] });
        void qc.invalidateQueries({ queryKey: ["media"] });
      }
      return status;
    },
    refetchInterval: (query) => (query.state.data?.running ? pollMs : false),
  });
}

export function useStartRefresh() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (scope: RefreshScope) =>
      unwrap(await api.POST("/api/library/refresh", { body: { scope } })),
    onSuccess: (job) => qc.setQueryData<RefreshStatus>(KEY, { running: true, job }),
    // A 409 means someone else's run is going: show it instead of the stale status.
    onError: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
}

/** Force-refresh one media item from its sources. */
export function useRefreshMedia(mediaId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/media/{media_id}/refresh", {
          params: { path: { media_id: mediaId } },
        }),
      ),
    onSuccess: (media) => {
      qc.setQueryData(["media", mediaId], media);
      void qc.invalidateQueries({ queryKey: ["library"] });
    },
  });
}
