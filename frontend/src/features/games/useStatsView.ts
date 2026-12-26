import { useSearchParams } from "react-router-dom";
import { useGames, useGroups, usePlayers } from "./api";
import { useGameStats, type GameStatsOut } from "./statsApi";
import { isFiltered, readFilters, withFilter, withoutFilters, type FilterKey, type StatsFilterValues } from "./statsQuery";

/**
 * The state every stats page shares: the filters from the URL, the stats for them and the picker
 * options. `playerId` is set on a player's own page only.
 */
export function useStatsView(playerId?: number) {
  const [sp, setSp] = useSearchParams();
  const f: StatsFilterValues = readFilters(sp);
  const filtered = isFiltered(f);
  const query = useGameStats({ year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind, playerId });
  // The game picker lists the games of the chosen kind only.
  const gameOptions = useGames({ limit: 200, sort: "name", archived: "include", kind: f.kind });
  // Archived groups are hidden from the picker unless the URL selects one (their history stays).
  const groupOptions = useGroups("include");
  const playerOptions = usePlayers("include");

  const setParam = (key: FilterKey, value: string) => setSp(withFilter(sp, key, value));
  const clear = () => setSp(withoutFilters(sp));

  const stats: GameStatsOut | undefined = query.data;
  const years = stats
    ? f.year && !stats.activity.available_years.includes(f.year)
      ? [f.year, ...stats.activity.available_years]
      : stats.activity.available_years
    : f.year
      ? [f.year]
      : [];
  const games = gameOptions.data?.items ?? [];
  const groups = (groupOptions.data ?? []).filter((g) => !g.archived || g.id === f.groupId);

  return {
    sp,
    f,
    filtered,
    query,
    stats,
    years,
    games,
    groups,
    players: playerOptions.data ?? [],
    setParam,
    clear,
  };
}

export type StatsView = ReturnType<typeof useStatsView>;
