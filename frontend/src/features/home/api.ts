import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";
import { useUpdateEntry } from "@/features/library/api";
import { useCurrentModule } from "@/modules/useCurrentModule";
import type { ModuleId } from "@/modules/registry";

export type Home = Schema["HomeOut"];
export type ContinueItem = Schema["ContinueItem"];

/**
 * Under the `library` key on purpose: the quick +1 mutation and the offline sync already
 * invalidate `["library"]`, which refreshes this page too.
 */
const KEY = ["library", "home"] as const;

/** The home data of one module (the hub asks for each module's own). */
export function useModuleHome(module: ModuleId, since: string) {
  return useQuery({
    queryKey: [...KEY, module, since],
    queryFn: async () => unwrap(await api.GET("/api/home", { params: { query: { since, module } } })),
  });
}

/** Everything on the home page; `since` is the "last visit" marker for the new-releases feed. */
export function useHome(since: string) {
  return useModuleHome(useCurrentModule().id, since);
}

/**
 * The +1 of a "Continue" card: sets the entry's progress to `next_progress` (the unit shown on
 * the card) through the library mutation, so it also works offline (queued and replayed).
 * A queued change cannot be refetched, so the cached card is advanced locally instead.
 */
export function useContinueStep() {
  const qc = useQueryClient();
  const update = useUpdateEntry();
  const step = (item: ContinueItem) =>
    update.mutate(
      { id: item.entry.id, patch: { progress: item.next_progress } },
      {
        onSuccess: (data) => {
          if (data !== null) return;
          qc.setQueriesData<Home>({ queryKey: KEY }, (home) =>
            home
              ? {
                  ...home,
                  continue: home.continue.map((c) =>
                    c.entry.id === item.entry.id
                      ? {
                          ...c,
                          entry: { ...c.entry, progress: item.next_progress },
                          next_unit: null,
                          next_progress: item.next_progress + 1,
                          behind: Math.max(0, c.behind - 1),
                        }
                      : c,
                  ),
                }
              : home,
          );
        },
      },
    );
  return { step, isPending: update.isPending, pendingId: update.isPending ? update.variables?.id : undefined, error: update.error };
}
