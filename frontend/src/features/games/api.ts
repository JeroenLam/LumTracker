import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type Game = Schema["GameOut"];
export type GameCreate = Schema["GameCreate"];
export type GameUpdate = Schema["GameUpdate"];
export type Player = Schema["PlayerOut"];
export type Play = Schema["PlayOut"];
export type PlayCreate = Schema["PlayCreate"];
export type PlayResultIn = Schema["PlayResultIn"];
export type BggHit = Schema["BggSearchHit"];
export type SteamHit = Schema["SteamSearchHit"];
export type PlayGroup = Schema["PlayGroupOut"];
export type PlayGroupCreate = Schema["PlayGroupCreate"];
export type PlayGroupUpdate = Schema["PlayGroupUpdate"];

export type GameKind = Schema["GameCreate"]["kind"];
export type GameSort = "name" | "last_played" | "plays" | "year";
export type ArchivedFilter = "exclude" | "include" | "only";

export interface GameParams {
  q?: string;
  sort?: GameSort;
  archived?: ArchivedFilter;
  kind?: GameKind;
  limit?: number;
  offset?: number;
}

/** Every Games query lives under this key, so any change refreshes the lists, counts and stats. */
export const GAMES_KEY = ["games"] as const;

export function useGames(p: GameParams, enabled = true) {
  return useQuery({
    queryKey: [...GAMES_KEY, "list", p],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/games", {
          params: { query: { ...p, q: p.q?.trim() || undefined } },
        }),
      ),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useGame(id: number) {
  return useQuery({
    queryKey: [...GAMES_KEY, "one", id],
    queryFn: async () =>
      unwrap(await api.GET("/api/games/{game_id}", { params: { path: { game_id: id } } })),
    enabled: Number.isInteger(id) && id > 0,
  });
}

export function useBggSearch(q: string) {
  return useQuery({
    queryKey: [...GAMES_KEY, "bgg", q],
    queryFn: async () =>
      unwrap(await api.GET("/api/games/search-bgg", { params: { query: { q } } })),
    enabled: q.trim().length > 0,
    retry: false,
    refetchOnWindowFocus: false,
    staleTime: 60_000,
  });
}

export function usePlayers(archived: ArchivedFilter = "exclude") {
  return useQuery({
    queryKey: [...GAMES_KEY, "players", archived],
    queryFn: async () =>
      unwrap(await api.GET("/api/games/players", { params: { query: { archived } } })).items,
  });
}

export function useGroups(archived: ArchivedFilter = "exclude") {
  return useQuery({
    queryKey: [...GAMES_KEY, "groups", archived],
    queryFn: async () =>
      unwrap(await api.GET("/api/games/groups", { params: { query: { archived } } })).items,
    placeholderData: keepPreviousData,
  });
}

export interface PlayParams {
  gameId?: number;
  playerId?: number;
  groupId?: number;
  limit?: number;
  offset?: number;
}

export function usePlays(p: PlayParams) {
  return useQuery({
    queryKey: [...GAMES_KEY, "plays", p],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/games/plays", {
          params: {
            query: {
              game_id: p.gameId,
              player_id: p.playerId,
              group_id: p.groupId,
              limit: p.limit,
              offset: p.offset,
            },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function usePlay(id: number) {
  return useQuery({
    queryKey: [...GAMES_KEY, "play", id],
    queryFn: async () =>
      unwrap(await api.GET("/api/games/plays/{play_id}", { params: { path: { play_id: id } } })),
    enabled: Number.isInteger(id) && id > 0,
  });
}

function useGamesMutation<V, R>(fn: (v: V) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => qc.invalidateQueries({ queryKey: GAMES_KEY }),
  });
}

export function useSteamSearch(q: string) {
  return useQuery({
    queryKey: [...GAMES_KEY, "steam", q],
    queryFn: async () =>
      unwrap(await api.GET("/api/games/search-steam", { params: { query: { q } } })),
    enabled: q.trim().length > 0,
    retry: false,
    refetchOnWindowFocus: false,
    staleTime: 60_000,
  });
}

export const useCreateGame = () =>
  useGamesMutation(async (body: GameCreate) => unwrap(await api.POST("/api/games", { body })));

export const useAddFromBgg = () =>
  useGamesMutation(async (bgg_id: number) =>
    unwrap(await api.POST("/api/games/from-bgg", { body: { bgg_id } })),
  );

export const useAddFromSteam = () =>
  useGamesMutation(async (app_id: number) =>
    unwrap(await api.POST("/api/games/from-steam", { body: { app_id } })),
  );

export const useUpdateGame = () =>
  useGamesMutation(async (v: { id: number; body: GameUpdate }) =>
    unwrap(
      await api.PATCH("/api/games/{game_id}", { params: { path: { game_id: v.id } }, body: v.body }),
    ),
  );

export const useArchiveGame = () =>
  useGamesMutation(async (v: { id: number; archive: boolean }) => {
    const params = { params: { path: { game_id: v.id } } };
    return unwrap(
      v.archive
        ? await api.POST("/api/games/{game_id}/archive", params)
        : await api.POST("/api/games/{game_id}/unarchive", params),
    );
  });

export const useDeleteGame = () =>
  useGamesMutation(async (id: number) =>
    unwrap(await api.DELETE("/api/games/{game_id}", { params: { path: { game_id: id } } })),
  );

export const useRefreshBgg = () =>
  useGamesMutation(async (id: number) =>
    unwrap(await api.POST("/api/games/{game_id}/refresh-bgg", { params: { path: { game_id: id } } })),
  );

export const useRefreshSteam = () =>
  useGamesMutation(async (id: number) =>
    unwrap(await api.POST("/api/games/{game_id}/refresh-steam", { params: { path: { game_id: id } } })),
  );

export const useCreatePlayer = () =>
  useGamesMutation(async (v: { name: string; colour?: string | null }) =>
    unwrap(await api.POST("/api/games/players", { body: v })),
  );

export const useUpdatePlayer = () =>
  useGamesMutation(async (v: { id: number; body: Schema["PlayerUpdate"] }) =>
    unwrap(
      await api.PATCH("/api/games/players/{player_id}", {
        params: { path: { player_id: v.id } },
        body: v.body,
      }),
    ),
  );

export const useDeletePlayer = () =>
  useGamesMutation(async (id: number) =>
    unwrap(await api.DELETE("/api/games/players/{player_id}", { params: { path: { player_id: id } } })),
  );

export const useMergePlayer = () =>
  useGamesMutation(async (v: { id: number; intoId: number }) =>
    unwrap(
      await api.POST("/api/games/players/{player_id}/merge", {
        params: { path: { player_id: v.id } },
        body: { into_id: v.intoId },
      }),
    ),
  );

export const useCreateGroup = () =>
  useGamesMutation(async (body: PlayGroupCreate) =>
    unwrap(await api.POST("/api/games/groups", { body })),
  );

export const useUpdateGroup = () =>
  useGamesMutation(async (v: { id: number; body: PlayGroupUpdate }) =>
    unwrap(
      await api.PATCH("/api/games/groups/{group_id}", {
        params: { path: { group_id: v.id } },
        body: v.body,
      }),
    ),
  );

export const useDeleteGroup = () =>
  useGamesMutation(async (id: number) =>
    unwrap(await api.DELETE("/api/games/groups/{group_id}", { params: { path: { group_id: id } } })),
  );

export const useCreatePlay = () =>
  useGamesMutation(async (body: PlayCreate) => unwrap(await api.POST("/api/games/plays", { body })));

export const useUpdatePlay = () =>
  useGamesMutation(async (v: { id: number; body: Schema["PlayUpdate"] }) =>
    unwrap(
      await api.PATCH("/api/games/plays/{play_id}", {
        params: { path: { play_id: v.id } },
        body: v.body,
      }),
    ),
  );

export const useDeletePlay = () =>
  useGamesMutation(async (id: number) =>
    unwrap(await api.DELETE("/api/games/plays/{play_id}", { params: { path: { play_id: id } } })),
  );
