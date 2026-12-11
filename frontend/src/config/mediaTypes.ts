/**
 * Media types the UI knows about. A new type (movie, series, ...) is added here and nowhere
 * else: tabs, filters and labels are all derived from this list.
 */
export interface MediaTypeConfig {
  /** Value of the backend's `media_type`. */
  id: string;
  label: string;
  /** What one tracked unit is called, singular and plural. */
  unit: { singular: string; plural: string };
  /** Verb for consuming a unit ("Watched 3 episodes"). */
  verb: string;
}

export const MEDIA_TYPES: readonly MediaTypeConfig[] = [
  { id: "anime", label: "Anime", unit: { singular: "episode", plural: "episodes" }, verb: "Watched" },
  { id: "manga", label: "Manga", unit: { singular: "chapter", plural: "chapters" }, verb: "Read" },
];

export function mediaType(id: string): MediaTypeConfig {
  return (
    MEDIA_TYPES.find((t) => t.id === id) ?? {
      id,
      label: id.charAt(0).toUpperCase() + id.slice(1),
      unit: { singular: "unit", plural: "units" },
      verb: "Completed",
    }
  );
}
