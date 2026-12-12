import { mediaType } from "@/config/mediaTypes";
import type { Entry } from "./api";

/** Release year of an entry's media, or null when unknown. */
export function entryYear(entry: Pick<Entry, "media">): number | null {
  return entry.media.year ?? null;
}

/** "2023 · TV": the year and format when known; falls back to the media type label. */
export function entryMeta(entry: Pick<Entry, "media">): string {
  const { format, media_type } = entry.media;
  const kind = format
    ? format.replace(/_/g, " ").toUpperCase()
    : mediaType(media_type).label;
  return [entryYear(entry), kind].filter((p) => p !== null).join(" · ");
}
