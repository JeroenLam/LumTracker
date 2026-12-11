import { mediaType } from "@/config/mediaTypes";
import type { Entry } from "./api";

/** "3 / 12 episodes", or "3 chapters" when the total is unknown. */
export function formatProgress(entry: Entry): string {
  const type = mediaType(entry.media.media_type);
  if (type.single) return entry.progress >= 1 ? "Watched" : "Not watched";
  const unit = type.unit;
  const total = entry.media.unit_count;
  const noun = (n: number) => (n === 1 ? unit.singular : unit.plural);
  return total ? `${entry.progress} / ${total} ${noun(total)}` : `${entry.progress} ${noun(entry.progress)}`;
}

export function atMax(entry: Entry): boolean {
  const total = entry.media.unit_count;
  return total !== null && total !== undefined && entry.progress >= total;
}
