import { mediaType } from "@/config/mediaTypes";
import { episodeCode } from "@/features/media/units";
import type { ContinueItem } from "./api";

const capital = (s: string) => `${s.charAt(0).toUpperCase()}${s.slice(1)}`;

/** What the +1 consumes: "S02E05 - Title", "Episode 5", "Chapter 12" or the film itself. */
export function nextLabel(item: ContinueItem): string {
  const type = mediaType(item.entry.media.media_type);
  const unit = item.next_unit;
  if (type.single) return unit?.title ?? "Movie";
  if (!unit) return `${capital(type.unit.singular)} ${item.next_progress}`;
  const code =
    unit.kind === "episode" && unit.season_number > 0
      ? episodeCode(unit.season_number, unit.number)
      : `${capital(unit.kind)} ${unit.number}`;
  return unit.title ? `${code} - ${unit.title}` : code;
}
