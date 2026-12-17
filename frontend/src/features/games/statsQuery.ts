import { KINDS } from "./kinds";
import type { GameKind } from "./api";

/** The filters of the stats pages, as they live in the URL (`?year=&game=&group=&kind=`). */
export interface StatsFilterValues {
  year?: number;
  gameId?: number;
  groupId?: number;
  kind?: GameKind;
  /** Only the legacy `?player=` of the game stats page reads this (it redirects to the player page). */
  playerId?: number;
}

export type FilterKey = "year" | "game" | "group" | "kind" | "player";

/** The filters that carry from one stats page to the other (the player is in the path). */
export const CARRIED_FILTERS = ["year", "game", "group", "kind"] as const;
const ALL_FILTERS: readonly FilterKey[] = ["year", "game", "group", "kind", "player"];

/** A positive integer from a query parameter or path segment, else `undefined`. */
export function idParam(raw: string | null | undefined): number | undefined {
  const n = Number(raw);
  return raw && Number.isInteger(n) && n > 0 ? n : undefined;
}

/** Reads the filters from the URL; bad values are ignored. */
export function readFilters(sp: URLSearchParams): StatsFilterValues {
  const rawYear = Number(sp.get("year"));
  const year = Number.isInteger(rawYear) && rawYear >= 1900 && rawYear <= 2200 ? rawYear : undefined;
  return {
    year,
    gameId: idParam(sp.get("game")),
    groupId: idParam(sp.get("group")),
    kind: KINDS.find((k) => k.value === sp.get("kind"))?.value,
    playerId: idParam(sp.get("player")),
  };
}

/** The filter part of a URL to carry to another stats page: `?year=2025&kind=web`, or "". */
export function carriedSearch(sp: URLSearchParams): string {
  const next = new URLSearchParams();
  for (const k of CARRIED_FILTERS) {
    const v = sp.get(k);
    if (v) next.set(k, v);
  }
  const s = next.toString();
  return s ? `?${s}` : "";
}

/** A copy of the search params with one filter set (or removed when the value is empty). */
export function withFilter(sp: URLSearchParams, key: FilterKey, value: string): URLSearchParams {
  const next = new URLSearchParams(sp);
  if (value) next.set(key, value);
  else next.delete(key);
  return next;
}

/** A copy of the search params without any stats filter. */
export function withoutFilters(sp: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams(sp);
  for (const k of ALL_FILTERS) next.delete(k);
  return next;
}

export function isFiltered(v: StatsFilterValues): boolean {
  return (
    v.year !== undefined || v.gameId !== undefined || v.groupId !== undefined || v.kind !== undefined
  );
}
