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
