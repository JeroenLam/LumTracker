import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";
import { AUTH_KEY, type AuthStatus } from "@/auth/useAuth";
import { enqueue } from "@/pwa/offlineQueue";
import { setUnreachable } from "@/pwa/useOnline";
import { PAGE_SIZE, type LibraryParams } from "./params";

export type Entry = Schema["EntryOut"];
export type EntryPatch = Schema["EntryFields"];
type Page = Schema["Page"];

const KEY = ["library"] as const;

export function useLibraryList(p: LibraryParams) {
  const query = {
    media_type: (p.type || undefined) as Schema["MediaType"] | undefined,
    status: p.status || undefined,
    genre: p.genre || undefined,
    q: p.q || undefined,
    sort: p.sort,
    descending: p.dir ? p.dir === "desc" : undefined,
    limit: PAGE_SIZE,
    offset: (p.page - 1) * PAGE_SIZE,
  };
  return useQuery({
    queryKey: [...KEY, "list", query],
    queryFn: async () => unwrap(await api.GET("/api/library", { params: { query } })),
    placeholderData: keepPreviousData,
    enabled: !p.group && !p.groups,
  });
}

export type FranchiseGroup = Schema["FranchiseGroupOut"];

/** The library grouped by franchise; pages count groups, not entries. */
export function useLibraryFranchises(p: LibraryParams) {
  const query = {
    media_type: (p.type || undefined) as Schema["MediaType"] | undefined,
    status: p.status || undefined,
    genre: p.genre || undefined,
    q: p.q || undefined,
    sort: p.sort,
    descending: p.dir ? p.dir === "desc" : undefined,
    limit: PAGE_SIZE,
    offset: (p.page - 1) * PAGE_SIZE,
  };
  return useQuery({
    queryKey: [...KEY, "franchises", query],
    queryFn: async () => unwrap(await api.GET("/api/library/franchises", { params: { query } })),
    placeholderData: keepPreviousData,
    enabled: p.group,
  });
}

export function useLibraryStats() {
  return useQuery({
    queryKey: [...KEY, "stats"],
    queryFn: async () => unwrap(await api.GET("/api/library/stats")),
  });
}

/**
 * PATCH an entry. The change is applied to every cached list at once and rolled back if the
 * request fails; lists and counts are refetched afterwards either way.
 */
export function useUpdateEntry() {
  const qc = useQueryClient();
  return useMutation({
    // Run even while offline: a quick +1 is queued instead of waiting for the network.
    networkMode: "always",
    mutationFn: async ({ id, patch }: { id: number; patch: EntryPatch }): Promise<Entry | null> => {
      const quickIncrement = Object.keys(definedOnly(patch)).join() === "progress";
      const queue = () => {
        const userId = qc.getQueryData<AuthStatus>(AUTH_KEY)?.user?.id;
        const title = findEntry(qc, id)?.media.title ?? "entry";
        setUnreachable(true);
        if (userId !== undefined) enqueue({ userId, entryId: id, title, to: patch.progress as number });
        return null; // queued: replayed when the connection is back
      };
      if (quickIncrement && !navigator.onLine) return queue();
      try {
        return unwrap(
          await api.PATCH("/api/library/{entry_id}", { params: { path: { entry_id: id } }, body: patch }),
        );
      } catch (err) {
        if (quickIncrement && err instanceof TypeError) return queue(); // network failure
        throw err;
      }
    },
    onMutate: async ({ id, patch }) => {
      await qc.cancelQueries({ queryKey: [...KEY, "list"] });
      const snapshot = qc.getQueriesData<Page>({ queryKey: [...KEY, "list"] });
      qc.setQueriesData<Page>({ queryKey: [...KEY, "list"] }, (page) =>
        page
          ? {
              ...page,
              items: page.items.map((e) =>
                e.id === id ? ({ ...e, ...definedOnly(patch) } as Entry) : e,
              ),
            }
          : page,
      );
      return { snapshot };
    },
    onError: (_err, _vars, ctx) => {
      ctx?.snapshot.forEach(([key, data]) => qc.setQueryData(key, data));
    },
    // A queued change is refreshed by the sync after reconnect, not now (it would revert the value).
    onSettled: (data) => (data === null ? undefined : qc.invalidateQueries({ queryKey: KEY })),
  });
}

function findEntry(qc: ReturnType<typeof useQueryClient>, id: number): Entry | undefined {
  for (const [, page] of qc.getQueriesData<Page>({ queryKey: [...KEY, "list"] })) {
    const hit = page?.items.find((e) => e.id === id);
    if (hit) return hit;
  }
  return undefined;
}

function definedOnly(patch: EntryPatch): Partial<Entry> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(patch)) {
    if (v !== undefined && !(v === null && (k === "status" || k === "progress" || k === "repeat_count"))) out[k] = v;
  }
  return out as Partial<Entry>;
}

export type SeasonSummary = Schema["SeasonSummaryOut"];

/** Mark a whole season (0 = specials) watched or unwatched, then refresh everything library-shaped. */
export function useMarkSeason(entryId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (vars: { season: number; completed: boolean }) =>
      unwrap(
        await api.POST("/api/library/{entry_id}/seasons/{season_number}/units", {
          params: { path: { entry_id: entryId, season_number: vars.season } },
          body: { completed: vars.completed },
        }),
      ),
    onSuccess: (result) => {
      qc.setQueryData(["entry", entryId], result.entry);
      void qc.invalidateQueries({ queryKey: KEY });
      void qc.invalidateQueries({ queryKey: ["media", result.entry.media.id] });
    },
  });
}
