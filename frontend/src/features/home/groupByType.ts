import { mediaType, type MediaTypeConfig } from "@/config/mediaTypes";

/** Anything with a media type: a Continue item, or a library entry. */
type Typed = { entry: { media: { media_type: string } } };

/** Order of the Continue sections on the Watch home; types not listed follow in the order they appear. */
export const WATCH_TYPE_ORDER = ["anime", "movie", "series", "manga", "book"];

/** Order of the Reading now sections on the Read home. */
export const READ_TYPE_ORDER = ["manga", "book"];

/**
 * Items split per media type: the types in `order` first (empty types left out), then any others,
 * each group keeping the items' own order.
 */
export function groupByType<T extends Typed>(
  items: T[],
  order: string[] = WATCH_TYPE_ORDER,
): { type: MediaTypeConfig; items: T[] }[] {
  const byType = new Map<string, T[]>();
  for (const item of items) {
    const id = item.entry.media.media_type;
    byType.set(id, [...(byType.get(id) ?? []), item]);
  }
  const ids = [
    ...order.filter((id) => byType.has(id)),
    ...[...byType.keys()].filter((id) => !order.includes(id)),
  ];
  return ids.map((id) => ({
    type: mediaType(id),
    items: byType.get(id) ?? [],
  }));
}
