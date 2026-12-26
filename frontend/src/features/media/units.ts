import type { Unit } from "./api";

export interface UnitGroup {
  key: string;
  kind: Unit["kind"];
  /** 0 when the media is not split into seasons. */
  season: number;
  units: Unit[];
}

const KIND_ORDER: Unit["kind"][] = ["episode", "chapter", "page", "volume", "movie"];

/** Group units by kind, then by season when `season_number > 0`; each group sorted by number. */
export function groupUnits(units: readonly Unit[]): UnitGroup[] {
  const groups = new Map<string, UnitGroup>();
  for (const u of units) {
    const season = u.season_number > 0 ? u.season_number : 0;
    const key = `${u.kind}:${season}`;
    let g = groups.get(key);
    if (!g) {
      g = { key, kind: u.kind, season, units: [] };
      groups.set(key, g);
    }
    g.units.push(u);
  }
  const out = [...groups.values()];
  for (const g of out) g.units.sort((a, b) => a.number - b.number || a.id - b.id);
  return out.sort(
    (a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind) || a.season - b.season,
  );
}

export function isUnreleased(unit: Unit, now: number = Date.now()): boolean {
  return unit.released_at !== null && new Date(unit.released_at).getTime() > now;
}


/** True when the group's kind is split into real seasons (some unit has `season_number > 0`). */
export function isSeasonal(units: readonly Unit[], kind: Unit["kind"]): boolean {
  return units.some((u) => u.kind === kind && u.season_number > 0);
}

const pad = (n: number) => (Number.isInteger(n) ? String(n).padStart(2, "0") : String(n));

/** "S02E05" (season 0 = specials: "S00E01"). */
export function episodeCode(season: number, number: number): string {
  return `S${pad(season)}E${pad(number)}`;
}

/**
 * The label of a season: "Specials" for season 0, `N Name` when the season has a name
 * (for example "1 First Season Name"), else "Season N".
 */
export function seasonName(season: number, name?: string | null): string {
  if (season === 0) return "Specials";
  const trimmed = name?.trim() ?? "";
  return trimmed ? `${season} ${trimmed}` : `Season ${season}`;
}

/**
 * The user's name for a season from the API's `season_names` map (keys are season numbers as
 * text), or `null` when it has none.
 */
export function storedSeasonName(names: Record<string, string> | null | undefined, season: number): string | null {
  return names?.[String(season)] ?? null;
}

export interface SeasonFacts {
  /** Year of the earliest known release date in the group, if any. */
  year: number | null;
  count: number;
}

/** What the units alone say about a season: its first-release year and unit count. */
export function seasonFacts(units: readonly Unit[]): SeasonFacts {
  const years = units
    .map((u) => (u.released_at ? new Date(u.released_at).getUTCFullYear() : NaN))
    .filter((y) => !Number.isNaN(y));
  return { year: years.length ? Math.min(...years) : null, count: units.length };
}
