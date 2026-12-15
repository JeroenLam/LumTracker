import type { ReactNode } from "react";
import type { EntryPatch } from "@/features/library/api";
import { EntryItem } from "@/features/library/EntryItem";
import { listClass, type ViewMode } from "@/features/library/useViewMode";
import type { GroupedItem } from "./api";
import { GroupSection } from "./GroupSection";

/**
 * The library with each group as a section (like a franchise: header, then its members as
 * normal entry cards). Entries in no group render as plain cards; neighbouring ones share a list.
 */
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
  const blocks: ReactNode[] = [];
  let loose: ReactNode[] = [];
  const flush = () => {
    if (loose.length === 0) return;
    blocks.push(
      <ul
        key={`l${blocks.length}`}
        aria-label="Library entries"
        className={listClass(view)}
      >
        {loose}
      </ul>,
    );
    loose = [];
  };
  items.forEach((item, i) => {
    if (item.kind === "group") {
      flush();
      blocks.push(
        <GroupSection
          key={`g${item.group.id}`}
          group={item.group}
          view={view}
          readOnly={readOnly}
          onUpdate={onUpdate}
        />,
      );
    } else {
      loose.push(
        <EntryItem
          key={`e${item.entry.id}`}
          entry={item.entry}
          eager={i < 6}
          view={view}
          readOnly={readOnly}
          onUpdate={onUpdate}
        />,
      );
    }
  });
  flush();
  return <div className="space-y-6">{blocks}</div>;
}
