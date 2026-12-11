import type { Unit } from "./api";

export interface UnitGroup {
  key: string;
  kind: Unit["kind"];
  /** 0 when the media is not split into seasons. */
  season: number;
  units: Unit[];
}

const KIND_ORDER: Unit["kind"][] = ["episode", "chapter", "volume", "movie"];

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

