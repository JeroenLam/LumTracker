import type { EntryPatch } from "@/features/library/api";
import { EntryItem } from "@/features/library/EntryItem";
import type { ViewMode } from "@/features/library/useViewMode";
import type { GroupedItem } from "./api";
import { GroupCard } from "./GroupCard";

/** The library with groups as collapsed cards; entries in no group render as usual. */
export function GroupedLibrary({
  items,
  view,
  readOnly,
  onUpdate,
}: {
  items: GroupedItem[];
  view: ViewMode;
  readOnly: boolean;
  onUpdate: (id: number, patch: EntryPatch) => void;
}) {
  const className =
    view === "grid"
      ? "grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6"
      : "flex flex-col gap-2";
  return (
    <ul aria-label="Library entries and groups" className={className}>
      {items.map((item, i) =>
        item.kind === "group" ? (
          <GroupCard
            key={`g${item.group.id}`}
            group={item.group}
            view={view}
            readOnly={readOnly}
            onUpdate={onUpdate}
          />
        ) : (
          <EntryItem
            key={`e${item.entry.id}`}
            entry={item.entry}
            eager={i < 6}
            view={view}
            readOnly={readOnly}
            onUpdate={onUpdate}
          />
        ),
      )}
    </ul>
  );
}
