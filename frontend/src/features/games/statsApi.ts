import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";
import { GAMES_KEY, type GameKind } from "./api";

export type GameStatsOut = Schema["GamesStatsOut"];
export type H2H = Schema["HeadToHead"];
export type H2HGame = Schema["HeadToHeadGame"];
export type GameRow = Schema["GameStats"];
export type PlayerRow = Schema["PlayerStats"];
export type GroupRow = Schema["PlayGroupStats"];
export type PlacementOut = Schema["PlacementOut"];
export type RivalriesOut = Schema["RivalriesOut"];
export type RivalryCell = Schema["RivalryCell"];
export type RivalryPair = Schema["RivalryPair"];
export type RivalryPlayer = Schema["RivalryPlayer"];
export type RatingsOut = Schema["RatingsOut"];
export type PlayerRating = Schema["PlayerRating"];
export type RatingRow = Schema["RatingRow"];
export type GameRating = Schema["GameRating"];
export type OverallOut = Schema["OverallStatsOut"];
export type OverallRow = Schema["OverallPlayerStats"];
export type FavouriteGame = Schema["FavouriteGame"];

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

/**
 * `GET /api/games/stats/overall`: one row per player with a play in the filter (wins, losses, draws, the
 * average finishing position out of 8 and the favourite game). Takes the stats filters but no `player_id`;
 * archived games and players are always included, as on the other pages (see `docs/games-stats.md`, All players).
 */
export function useOverallStats(f: Omit<StatsFilter, "playerId">) {
  return useQuery({
    queryKey: [...GAMES_KEY, "overall", f.year ?? "all", f.gameId ?? "any", f.groupId ?? "any", f.kind ?? "any"],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/games/stats/overall", {
          params: {
            query: { year: f.year, game_id: f.gameId, group_id: f.groupId, kind: f.kind, include_archived: true },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

/**
 * `GET /api/games/rivalries`: the who-beats-whom matrix (see `docs/games-stats.md`, Rivalries). Takes the
 * period, game, group and kind filters; the archived players are always included, as on the other pages.
 */
export function useRivalries(f: StatsFilter) {
  return useQuery({
    queryKey: [...GAMES_KEY, "rivalries", f.year ?? "all", f.gameId ?? "any", f.groupId ?? "any", f.kind ?? "any"],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/games/rivalries", {
          params: { query: { year: f.year, game_id: f.gameId, group_id: f.groupId, kind: f.kind } },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

/**
 * `GET /api/games/players/{player_id}/placements`: where one player places in the plays (normalised for
 * the player count, see `docs/games-stats.md`). Takes the same filters as the stats; `playerId` is required.
 */
export function usePlayerPlacements(f: StatsFilter & { playerId: number }) {
  return useQuery({
    queryKey: [
      ...GAMES_KEY,
      "placements",
      f.playerId,
      f.year ?? "all",
      f.gameId ?? "any",
      f.groupId ?? "any",
      f.kind ?? "any",
    ],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/games/players/{player_id}/placements", {
          params: {
            path: { player_id: f.playerId },
            query: { year: f.year, game_id: f.gameId, group_id: f.groupId, kind: f.kind },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

/**
 * `GET /api/games/ratings`: Elo ratings over the filtered plays (see `docs/games-stats.md`, "Rating").
 * Takes the stats filters. `playerId` narrows the output to that player (their rating and history), not
 * the plays the ratings are computed from.
 */
export function useRatings(f: StatsFilter) {
  return useQuery({
    queryKey: [
      ...GAMES_KEY,
      "ratings",
      f.year ?? "all",
      f.gameId ?? "any",
      f.playerId ?? "any",
      f.groupId ?? "any",
      f.kind ?? "any",
    ],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/games/ratings", {
          params: {
            query: { year: f.year, game_id: f.gameId, player_id: f.playerId, group_id: f.groupId, kind: f.kind },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

/**
 * One player's row of the per-game table, read from the `by_game` of a `player_id` query: the
 * plays with them, and their own wins from the game's `opponents` (the top five, so `wins` and
 * `win_rate` are `null` for a player cut from that list in a game with many players).
 */
export interface PlayerGameRow {
  game_id: number;
  name: string;
  archived: boolean;
  plays: number;
  wins: number | null;
  win_rate: number | null;
  /**
   * Decided plays the win rate is based on. Known for the "me" row (my wins + losses + draws); `null` for
   * other players, whose decided plays per game the API does not return (see `docs/games-stats.md`).
   */
  decided: number | null;
  /** My wins in these plays (versus this player). */
  my_wins: number;
  /** My draws in these plays (versus this player). */
  my_draws: number;
  last_played_at: string | null;
}

/** `isMe`: the "me" player is not in the opponents list, so their figures are the game's own. */
export function playerGameRows(stats: GameStatsOut, playerId: number, isMe: boolean): PlayerGameRow[] {
  return stats.by_game.map((g) => {
    const own = isMe ? { wins: g.my_wins, win_rate: g.my_win_rate } : g.opponents.find((o) => o.player_id === playerId);
    return {
      game_id: g.game_id,
      name: g.name,
      archived: g.archived,
      plays: g.plays,
      wins: own?.wins ?? null,
      win_rate: own?.win_rate ?? null,
      decided: isMe ? g.my_wins + g.my_losses + g.my_draws : null,
      my_wins: g.my_wins,
      my_draws: g.my_draws,
      last_played_at: g.last_played_at,
    };
  });
}

/**
 * `GET /api/games/players/{player_id}/comparisons`: for each other player, how often they finished
 * above or below `playerId` over the plays they shared (see `docs/games-stats.md`, "Finishing
 * comparisons"). Takes the same filters as the stats; `playerId` is required.
 */
export function usePlayerComparisons(f: StatsFilter & { playerId: number }) {
  return useQuery({
    queryKey: [
      ...GAMES_KEY,
      "comparisons",
      f.playerId,
      f.year ?? "all",
      f.gameId ?? "any",
      f.groupId ?? "any",
      f.kind ?? "any",
    ],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/games/players/{player_id}/comparisons", {
          params: {
            path: { player_id: f.playerId },
            query: { year: f.year, game_id: f.gameId, group_id: f.groupId, kind: f.kind },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}
