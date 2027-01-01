import type { ActivityCategory } from "./api";

export interface CategoryInfo {
  label: string;
  /** Unit of the category, as the UI shows it (see docs/wrapped.md). */
  unit: { singular: string; plural: string };
}

/** Display order is the API's; this only adds the labels and units. */
export const CATEGORY_INFO: Record<ActivityCategory, CategoryInfo> = {
  anime: { label: "Anime", unit: { singular: "episode", plural: "episodes" } },
  series: { label: "Series", unit: { singular: "episode", plural: "episodes" } },
  movie: { label: "Movies", unit: { singular: "movie", plural: "movies" } },
  manga: { label: "Manga", unit: { singular: "chapter", plural: "chapters" } },
  book: { label: "Books", unit: { singular: "page", plural: "pages" } },
  game: { label: "Games", unit: { singular: "play", plural: "plays" } },
};

/** `3 episodes`, `1 episode`. */
export function countOf(n: number, unit: CategoryInfo["unit"]): string {
  return `${n.toLocaleString()} ${n === 1 ? unit.singular : unit.plural}`;
}

export interface MonthNames {
  /** Full month names, January first. */
  long: string[];
  /** Short month names, January first. */
  short: string[];
}

/** Month names in the user's locale (the browser default), not English. */
export function monthNames(): MonthNames {
  const name = (month: "long" | "short", m: number) =>
    new Intl.DateTimeFormat(undefined, { month, timeZone: "UTC" }).format(new Date(Date.UTC(2000, m, 1)));
  const months = Array.from({ length: 12 }, (_, i) => i);
  return {
    long: months.map((m) => name("long", m)),
    short: months.map((m) => name("short", m)),
  };
}

/** A year from the URL, or undefined when it is missing or not a year the API accepts. */
export function parseYear(raw: string | null): number | undefined {
  if (raw === null || !/^\d{4}$/.test(raw.trim())) return undefined;
  const year = Number(raw);
  return year >= 1970 && year <= 9999 ? year : undefined;
}
