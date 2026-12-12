import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type MediaDetail = Schema["MediaDetailOut"];
export type EntryDetail = Schema["EntryDetail"];
export type Unit = Schema["UnitOut"];
export type EntryFields = Schema["EntryFields"];
export type MarkUnits = Schema["MarkUnits"];

export function useMedia(id: number) {
  return useQuery({
    queryKey: ["media", id],
    queryFn: async () => unwrap(await api.GET("/api/media/{media_id}", { params: { path: { media_id: id } } })),
    enabled: Number.isInteger(id) && id > 0,
  });
}

/** The user's entry including the ids of units marked consumed. */
export function useEntryDetail(entryId: number | null) {
  return useQuery({
    queryKey: ["entry", entryId],
    queryFn: async () =>
      unwrap(await api.GET("/api/library/{entry_id}", { params: { path: { entry_id: entryId as number } } })),
    enabled: entryId !== null,
  });
}

/** Everything that shows library data is refetched after a change. */
function useRefresh(mediaId: number) {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: ["media", mediaId] });
    void qc.invalidateQueries({ queryKey: ["library"] });
  };
}

export function useAddEntry(mediaId: number) {
  const refresh = useRefresh(mediaId);
  return useMutation({
    mutationFn: async (status: Schema["LibraryStatus"]) =>
      unwrap(await api.POST("/api/library", { body: { media_id: mediaId, status } })),
    onSuccess: refresh,
  });
}

export function useUpdateEntryDetail(mediaId: number, entryId: number) {
  const qc = useQueryClient();
  const refresh = useRefresh(mediaId);
  return useMutation({
    mutationFn: async (patch: EntryFields) =>
      unwrap(
        await api.PATCH("/api/library/{entry_id}", { params: { path: { entry_id: entryId } }, body: patch }),
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["entry", entryId] });
      refresh();
    },
  });
}

export function useRemoveEntry(mediaId: number, entryId: number) {
  const qc = useQueryClient();
  const refresh = useRefresh(mediaId);
  return useMutation({
    mutationFn: async () =>
      unwrap(await api.DELETE("/api/library/{entry_id}", { params: { path: { entry_id: entryId } } })),
    onSuccess: () => {
      qc.removeQueries({ queryKey: ["entry", entryId] });
      refresh();
    },
  });
}

export function useMarkUnits(mediaId: number, entryId: number) {
  const qc = useQueryClient();
  const refresh = useRefresh(mediaId);
  return useMutation({
    mutationFn: async (body: MarkUnits) =>
      unwrap(
        await api.POST("/api/library/{entry_id}/units", { params: { path: { entry_id: entryId } }, body }),
      ),
    onSuccess: (result) => {
      qc.setQueryData(["entry", entryId], result.entry);
      refresh();
    },
  });
}

/** Rate one season (0-100); the response is the refreshed entry. */
export function useSetSeasonScore(mediaId: number, entryId: number) {
  const qc = useQueryClient();
  const refresh = useRefresh(mediaId);
  return useMutation({
    mutationFn: async (vars: { season: number; score: number }) =>
      unwrap(
        await api.PUT("/api/library/{entry_id}/seasons/{season_number}/score", {
          params: { path: { entry_id: entryId, season_number: vars.season } },
          body: { score: vars.score },
        }),
      ),
    onSuccess: (entry) => {
      qc.setQueryData(["entry", entryId], entry);
      refresh();
    },
  });
}

export function useClearSeasonScore(mediaId: number, entryId: number) {
  const qc = useQueryClient();
  const refresh = useRefresh(mediaId);
  return useMutation({
    mutationFn: async (season: number) =>
      unwrap(
        await api.DELETE("/api/library/{entry_id}/seasons/{season_number}/score", {
          params: { path: { entry_id: entryId, season_number: season } },
        }),
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["entry", entryId] });
      refresh();
    },
  });
}

export type RelinkResult = Schema["RelinkOut"];
export type SearchResult = Schema["ResultOut"];

/** Request body that points the entry at a search result (local id, else provider reference). */
export function relinkBody(result: SearchResult, extra: { merge?: boolean; dry_run?: boolean } = {}): Schema["RelinkRequest"] {
  const flags = { merge: extra.merge ?? false, dry_run: extra.dry_run ?? false };
  if (result.media_id != null) return { media_id: result.media_id, ...flags };
  const source = result.sources[0];
  if (!source) throw new Error("This result has no provider to link from");
  return { provider: source.provider, external_id: source.external_id, media_type: result.media_type, ...flags };
}

/** "Wrong match?": preview (`dry_run`) or perform the re-link; success refetches everything. */
export function useRelink(mediaId: number, entryId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (vars: { result: SearchResult; merge?: boolean; dry_run?: boolean }) =>
      unwrap(
        await api.POST("/api/library/{entry_id}/relink", {
          params: { path: { entry_id: entryId } },
          body: relinkBody(vars.result, { merge: vars.merge, dry_run: vars.dry_run }),
        }),
      ),
    onSuccess: (out) => {
      if (out.dry_run) return;
      void qc.invalidateQueries({ queryKey: ["media"] });
      void qc.invalidateQueries({ queryKey: ["entry"] });
      void qc.invalidateQueries({ queryKey: ["library"] });
      void qc.invalidateQueries({ queryKey: ["search"] });
      qc.removeQueries({ queryKey: ["media", mediaId] });
    },
  });
}
