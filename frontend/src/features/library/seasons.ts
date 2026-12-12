import type { Entry, SeasonSummary } from "./api";

/** Seasons in display order: numbered seasons ascending, specials (0) last. */
export function orderedSeasons(seasons: readonly SeasonSummary[]): SeasonSummary[] {
  return [...seasons].sort(
    (a, b) => Number(a.season_number === 0) - Number(b.season_number === 0) || a.season_number - b.season_number,
  );
}

/** True when the entry has per-season data to show (series with real seasons). */
export function hasSeasons(entry: Pick<Entry, "seasons">): boolean {
  return (entry.seasons?.length ?? 0) > 0;
}
