import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { getModule, type ModuleId } from "@/modules/registry";
import { useCurrentModule } from "@/modules/useCurrentModule";
import { api, unwrap, type Schema } from "@/api/client";
import type { Entry } from "@/features/library/api";
import type { LibraryParams } from "@/features/library/params";
import { GROUPS_KEY as KEY, groupsQuery } from "@/features/library/queries";

export type Group = Schema["GroupOut"];
export type GroupMember = Schema["GroupMemberOut"];
export type GroupedItem = Schema["GroupedPage"]["items"][number];
export type Suggestion = Schema["Suggestion"];
export type SuggestedMember = Schema["SuggestedMember"];

// Every group query lives under the library key (see `library/queries.ts`), so any change to an
// entry (progress, status) and any group edit refreshes group totals along with the library lists.

/**
 * The user's groups. With `module`, only the groups that have a member of one of the module's
 * media types (plus empty groups, which are still being filled); one mixing modules shows in both.
 */
export function useGroups(module?: ModuleId) {
  return useQuery({
    queryKey: [...KEY, "all"],
    queryFn: async () => unwrap(await api.GET("/api/groups")).items,
    select: (groups) => {
      if (!module) return groups;
      const types = getModule(module).mediaTypes;
      return groups.filter((g) => g.members.length === 0 || g.members.some((m) => types.includes(m.entry.media.media_type)));
    },
  });
}

export function useGroup(id: number) {
  return useQuery({
    queryKey: [...KEY, "one", id],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/groups/{group_id}", {
          params: { path: { group_id: id } },
        }),
      ),
    enabled: Number.isInteger(id) && id > 0,
  });
}

/** The library with each group collapsed into one item; pages count items. */
export function useGroupedLibrary(p: LibraryParams) {
  return useQuery({ ...groupsQuery(p), enabled: p.groups });
}

/** Library entries to pick members from (title search). */
export function useEntrySearch(q: string) {
  const module = useCurrentModule().id;
  return useQuery({
    queryKey: ["library", "group-picker", module, q],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/library", {
          params: { query: { module, q: q || undefined, limit: 12, sort: "title" } },
        }),
      ),
    enabled: q.trim().length > 0,
    placeholderData: keepPreviousData,
  });
}

function useGroupMutation<V>(fn: (v: V) => Promise<Group | undefined>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["library"] }),
  });
}

export const useCreateGroup = () =>
  useGroupMutation(async (body: Schema["GroupCreate"]) =>
    unwrap(await api.POST("/api/groups", { body })),
  );

export const useUpdateGroup = (id: number) =>
  useGroupMutation(async (body: Schema["GroupUpdate"]) =>
    unwrap(
      await api.PATCH("/api/groups/{group_id}", {
        params: { path: { group_id: id } },
        body,
      }),
    ),
  );

export function useDeleteGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => {
      unwrap(
        await api.DELETE("/api/groups/{group_id}", {
          params: { path: { group_id: id } },
        }),
      );
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["library"] }),
  });
}

export const useAddMember = (groupId: number) =>
  useGroupMutation(async (body: Schema["MemberAdd"]) =>
    unwrap(
      await api.POST("/api/groups/{group_id}/members", {
        params: { path: { group_id: groupId } },
        body,
      }),
    ),
  );

export const useRemoveMember = (groupId: number) =>
  useGroupMutation(async (entryId: number) =>
    unwrap(
      await api.DELETE("/api/groups/{group_id}/members/{entry_id}", {
        params: { path: { group_id: groupId, entry_id: entryId } },
      }),
    ),
  );

export const useSetLabel = (groupId: number) =>
  useGroupMutation(
    async ({ entryId, label }: { entryId: number; label: string | null }) =>
      unwrap(
        await api.PATCH("/api/groups/{group_id}/members/{entry_id}", {
          params: { path: { group_id: groupId, entry_id: entryId } },
          body: { label },
        }),
      ),
  );

export const useReorder = (groupId: number) =>
  useGroupMutation(async (entryIds: number[]) =>
    unwrap(
      await api.PUT("/api/groups/{group_id}/order", {
        params: { path: { group_id: groupId } },
        body: { entry_ids: entryIds },
      }),
    ),
  );

/** Franchise-based candidates for a work (nothing is created). */
export function useSuggest() {
  return useMutation({
    mutationFn: async (mediaId: number) =>
      unwrap(
        await api.POST("/api/groups/suggest", {
          params: { query: { media_id: mediaId } },
        }),
      ),
  });
}

/** Move `from` to `to` in a list (pure helper for reordering). */
export function moved<T>(items: readonly T[], from: number, to: number): T[] {
  const out = [...items];
  if (from < 0 || from >= out.length || to < 0 || to >= out.length) return out;
  const [item] = out.splice(from, 1);
  out.splice(to, 0, item as T);
  return out;
}

/** Entries shown by a grouped page (for the genre suggestions of the filter bar). */
export function entriesOf(items: GroupedItem[]): Entry[] {
  return items.flatMap((i) =>
    i.kind === "group" ? i.group.members.map((m) => m.entry) : [i.entry],
  );
}
