import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, unwrap, type Schema } from "@/api/client";
import { useCurrentModule } from "@/modules/useCurrentModule";

export type SearchResult = Schema["ResultOut"];
export type SearchResponse = Schema["SearchOut"];
export type LibraryStatus = Schema["LibraryStatus"];
export type MediaTypeId = Schema["MediaType"];

export const STATUS_OPTIONS: { value: LibraryStatus; label: string }[] = [
  { value: "planning", label: "Planning" },
  { value: "current", label: "In progress" },
  { value: "completed", label: "Completed" },
  { value: "paused", label: "Paused" },
  { value: "dropped", label: "Dropped" },
];

/** Stable identity of a result across refetches. */
export function resultKey(r: SearchResult): string {
  if (r.media_id != null) return `media:${r.media_id}`;
  const s = r.sources[0];
  return s ? `${s.provider}:${s.external_id}:${r.media_type}` : `${r.media_type}:${r.title}`;
}

export function useSearch(q: string, type: string | null) {
  const module = useCurrentModule().id;
  return useQuery({
    queryKey: ["search", module, q, type],
    enabled: q.length > 0,
    queryFn: async ({ signal }) =>
      unwrap(
        await api.GET("/api/search", {
          params: { query: { q, module, type: (type ?? undefined) as MediaTypeId | undefined } },
          signal,
        }),
      ),
  });
}

/** Request body: by `media_id` when LumTracker has the work, otherwise by provider reference. */
export function addBody(result: SearchResult, status: LibraryStatus): Schema["AddEntry"] {
  if (result.media_id != null) return { media_id: result.media_id, status };
  const source = result.sources[0];
  if (!source) throw new ApiError(0, "This result has no provider to add it from");
  return {
    provider: source.provider,
    external_id: source.external_id,
    media_type: result.media_type,
    status,
  };
}

export function useAddToLibrary(result: SearchResult) {
  const client = useQueryClient();
  const key = resultKey(result);

  const markInLibrary = (entryId: number | null) => {
    // Search and discovery responses share the result shape; flip the card in both caches.
    for (const root of ["search", "discover"]) {
      client.setQueriesData<{ results: SearchResult[] }>({ queryKey: [root] }, (old) =>
        old && {
          ...old,
          results: old.results.map((r) =>
            resultKey(r) === key ? { ...r, in_library: true, library_entry_id: entryId } : r,
          ),
        },
      );
    }
    void client.invalidateQueries({ queryKey: ["library"] });
  };

  return useMutation({
    mutationFn: async (status: LibraryStatus) =>
      unwrap(await api.POST("/api/library", { body: addBody(result, status) })),
    onSuccess: (entry) => markInLibrary(entry.id),
    onError: (error) => {
      // 409: it is already there (e.g. added in another tab); show it as such.
      if (error instanceof ApiError && error.status === 409) {
        markInLibrary(result.library_entry_id);
        void client.invalidateQueries({ queryKey: ["search"] });
      }
    },
  });
}
