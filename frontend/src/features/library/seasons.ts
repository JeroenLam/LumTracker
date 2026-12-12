import type { Entry, SeasonSummary } from "./api";

/** Seasons in display order: numbered seasons ascending, specials (0) last. */
export function orderedSeasons(
  seasons: readonly SeasonSummary[],
): SeasonSummary[] {
  return [...seasons].sort(
    (a, b) =>
      Number(a.season_number === 0) - Number(b.season_number === 0) ||
      a.season_number - b.season_number,
  );
}

/** True when the entry has per-season data to show (series with real seasons). */
export function hasSeasons(entry: Pick<Entry, "seasons">): boolean {
  return (entry.seasons?.length ?? 0) > 0;
}

/** Smallest share of the bar a season gets, so a two-episode season stays visible. */
export const MIN_SEGMENT_SHARE = 0.08;

/** True when the entry has several seasons, i.e. when one bar per season is worth drawing. */
export function isMultiSeason(entry: Pick<Entry, "seasons">): boolean {
  return (entry.seasons?.length ?? 0) >= 2;
}

/** Flex-grow per season: its share of all episodes, never below `MIN_SEGMENT_SHARE`. */
export function segmentShares(
  seasons: readonly Pick<SeasonSummary, "unit_count">[],
): number[] {
  const total = seasons.reduce((sum, s) => sum + s.unit_count, 0);
  return seasons.map((s) =>
    total > 0
      ? Math.max(s.unit_count / total, MIN_SEGMENT_SHARE)
      : 1 / seasons.length,
  );
}
