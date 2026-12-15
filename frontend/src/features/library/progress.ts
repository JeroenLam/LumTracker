import { mediaType } from "@/config/mediaTypes";
import type { Entry } from "./api";

/**
 * The total progress is measured against: the units that are out now (`units_out`), falling
 * back to the announced `unit_count` when the API did not provide it. Null when unknown.
 */
export function unitsTotal(media: {
  units_out?: number | null;
  unit_count?: number | null;
}): number | null {
  return media.units_out ?? media.unit_count ?? null;
}

/**
 * A book's position: "Page 120 of 340" (or "Page 120" when the page count is unknown). Before the
 * first page it reads "Not started" with the length of the book.
 */
export function formatPage(page: number, total: number | null): string {
  if (page <= 0) return total ? `Not started · ${total} pages` : "Not started";
  return total ? `Page ${page} of ${total}` : `Page ${page}`;
}

/** "3 / 12 episodes", or "3 chapters" when the total is unknown; "Page 3 of 12" for a book. */
export function formatProgress(entry: Entry): string {
  const type = mediaType(entry.media.media_type);
  if (type.single) return entry.progress >= 1 ? "Watched" : "Not watched";
  const unit = type.unit;
  const total = unitsTotal(entry.media);
  if (entry.media.media_type === "book") return formatPage(entry.progress, total);
  const noun = (n: number) => (n === 1 ? unit.singular : unit.plural);
  return total
    ? `${entry.progress} / ${total} ${noun(total)}`
    : `${entry.progress} ${noun(entry.progress)}`;
}

export function atMax(entry: Entry): boolean {
  const total = unitsTotal(entry.media);
  return total !== null && entry.progress >= total;
}

export interface ProgressValue {
  /** Units done, clamped to `max`. */
  now: number;
  /** Total units, or null when unknown (indeterminate). */
  max: number | null;
}

/** Numbers for the progress bar: a completed entry is full, an unknown total is indeterminate. */
export function progressValue(entry: Entry): ProgressValue {
  const type = mediaType(entry.media.media_type);
  const total = type.single ? 1 : unitsTotal(entry.media);
  if (!total) return { now: entry.progress, max: null };
  if (entry.status === "completed") return { now: total, max: total };
  return { now: Math.min(entry.progress, total), max: total };
}
