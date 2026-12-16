import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";
import { GAMES_KEY, type GameKind } from "./api";

export type GameStatsOut = Schema["GamesStatsOut"];
export type H2H = Schema["HeadToHead"];
export type H2HGame = Schema["HeadToHeadGame"];
export type GameRow = Schema["GameStats"];
export type PlayerRow = Schema["PlayerStats"];
export type GroupRow = Schema["PlayGroupStats"];

export interface StatsFilter {
  year?: number;
  gameId?: number;
  playerId?: number;
  groupId?: number;
  kind?: GameKind;
}

/** `GET /api/games/stats`; archived games and players are always included (history is complete). */
export function useGameStats(f: StatsFilter) {
  return useQuery({
    queryKey: [
      ...GAMES_KEY,
      "stats",
      f.year ?? "all",
      f.gameId ?? "any",
      f.playerId ?? "any",
      f.groupId ?? "any",
      f.kind ?? "any",
    ],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/games/stats", {
          params: {
            query: {
              year: f.year,
              game_id: f.gameId,
              player_id: f.playerId,
              group_id: f.groupId,
              kind: f.kind,
              include_archived: true,
            },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}
