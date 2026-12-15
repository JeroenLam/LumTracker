import { mediaType } from "@/config/mediaTypes";
import type { Entry } from "./api";

/** Release year of an entry's media, or null when unknown. */
export function entryYear(entry: Pick<Entry, "media">): number | null {
  return entry.media.year ?? null;
}

/** The author names of a book ("Frank Herbert, Brian Herbert"); empty for other media. */
export function entryAuthors(entry: Pick<Entry, "media">): string {
  if (entry.media.media_type !== "book") return "";
  return (entry.media.authors ?? []).join(", ");
}

/**
 * "2023 · TV": the year and format when known; falls back to the media type label. A book shows
 * its year and publisher instead ("1965 · Chilton Books").
 */
export function entryMeta(entry: Pick<Entry, "media">): string {
  const { format, media_type } = entry.media;
  if (media_type === "book") {
    const parts = [entryYear(entry)?.toString() ?? null, entry.media.publisher ?? null].filter(
      (p): p is string => !!p,
    );
    return parts.length > 0 ? parts.join(" · ") : mediaType(media_type).label;
  }
  const kind = format
    ? format.replace(/_/g, " ").toUpperCase()
    : mediaType(media_type).label;
  return [entryYear(entry), kind].filter((p) => p !== null).join(" · ");
}
