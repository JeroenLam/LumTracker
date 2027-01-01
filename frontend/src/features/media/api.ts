import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, unwrap, type Schema } from "@/api/client";
import { prefetchNow, useIntentPrefetch } from "@/api/prefetch";

export type MediaDetail = Schema["MediaDetailOut"];
export type EntryDetail = Schema["EntryDetail"];
export type Unit = Schema["UnitOut"];
export type EntryFields = Schema["EntryFields"];
export type MarkUnits = Schema["MarkUnits"];

/** Shared by the media page and the card-hover prefetch, so both read the same cache entry. */
export const mediaQuery = (id: number) => ({
  queryKey: ["media", id] as const,
  queryFn: async () =>
    unwrap(
      await api.GET("/api/media/{media_id}", {
        params: { path: { media_id: id } },
      }),
    ),
  staleTime: 30_000,
});

export function useMedia(id: number) {
  return useQuery({
    ...mediaQuery(id),
    enabled: Number.isInteger(id) && id > 0,
  });
}

/** Handlers for a link to the media page: prefetch its data once the pointer rests on it. */
export function usePrefetchMedia(id: number) {
  const client = useQueryClient();
  return useIntentPrefetch(() => prefetchNow(client, mediaQuery(id)), 120);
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

export type ManualBookBody = Schema["ManualBookIn"];

/** Create a book no provider knows (`POST /api/media/manual`); add it to a library afterwards. */
export function useCreateManualBook() {
  return useMutation({
    mutationFn: async (body: ManualBookBody) => unwrap(await api.POST("/api/media/manual", { body })),
  });
}

export type ManualSeriesBody = Schema["ManualSeriesIn"];
export type ManualSeriesPatch = Schema["ManualSeriesPatch"];

/** Create an anime or series no provider lists (`POST /api/media/manual/series`); add it to a library afterwards. */
export function useCreateManualSeries() {
  return useMutation({
    mutationFn: async (body: ManualSeriesBody) => unwrap(await api.POST("/api/media/manual/series", { body })),
  });
}

/** Change a hand-made series (`PATCH /api/media/{id}/manual-series`); the answer is the refreshed media. */
export function useUpdateManualSeries(mediaId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: ManualSeriesPatch) =>
      unwrap(
        await api.PATCH("/api/media/{media_id}/manual-series", {
          params: { path: { media_id: mediaId } },
          body,
        }),
      ),
    onSuccess: (media) => {
      qc.setQueryData(["media", mediaId], media);
      void qc.invalidateQueries({ queryKey: ["library"] });
    },
  });
}

/** Set or clear the user's season names of an anime or series (`PUT /api/media/{id}/season-names`). */
export function useSetSeasonNames(mediaId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: Schema["SeasonNamesIn"]) =>
      unwrap(
        await api.PUT("/api/media/{media_id}/season-names", {
          params: { path: { media_id: mediaId } },
          body,
        }),
      ),
    onSuccess: (media) => {
      qc.setQueryData(["media", mediaId], media);
      void qc.invalidateQueries({ queryKey: ["library"] });
    },
  });
}

/** The existing book's id when the server refused a duplicate ISBN (`409`), else `null`. */
export function duplicateMediaId(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const details = (error.body as { error?: { details?: { media_id?: unknown } } } | undefined)?.error?.details;
  return typeof details?.media_id === "number" ? details.media_id : null;
}

export type BookEdit = Schema["BookPatch"];

/**
 * Edit a book's metadata (`PATCH /api/media/{id}/book`) or hand fields back to the providers with
 * `reset`. The answer is the refreshed detail, which replaces the cached media.
 */
export function useEditBook(mediaId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: BookEdit) =>
      unwrap(
        await api.PATCH("/api/media/{media_id}/book", {
          params: { path: { media_id: mediaId } },
          body,
        }),
      ),
    onSuccess: (media) => {
      qc.setQueryData(["media", mediaId], media);
      void qc.invalidateQueries({ queryKey: ["library"] });
    },
  });
}

/**
 * Hand one pinned field back to the providers. A failed refresh (`502`) still hands the field
 * back on the server, so the media is refetched on failure too.
 */
export function useResetBookField(mediaId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (field: string) =>
      unwrap(
        await api.PATCH("/api/media/{media_id}/book", {
          params: { path: { media_id: mediaId } },
          body: { reset: [field] },
        }),
      ),
    onSuccess: (media) => {
      qc.setQueryData(["media", mediaId], media);
      void qc.invalidateQueries({ queryKey: ["library"] });
    },
    onError: () => {
      void qc.invalidateQueries({ queryKey: ["media", mediaId] });
    },
  });
}
