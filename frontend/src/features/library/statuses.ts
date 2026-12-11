import type { Schema } from "@/api/client";

export type LibraryStatus = Schema["LibraryStatus"];
export type SortKey = Schema["SortKey"];

export const STATUSES: readonly { id: LibraryStatus; label: string }[] = [
  { id: "planning", label: "Planning" },
  { id: "current", label: "Current" },
  { id: "completed", label: "Completed" },
  { id: "paused", label: "Paused" },
  { id: "dropped", label: "Dropped" },
  { id: "repeating", label: "Repeating" },
];

export const SORTS: readonly { id: SortKey; label: string }[] = [
  { id: "updated", label: "Last updated" },
  { id: "added", label: "Date added" },
  { id: "title", label: "Title" },
  { id: "score", label: "Score" },
  { id: "progress", label: "Progress" },
];

export function statusLabel(id: string): string {
  return STATUSES.find((s) => s.id === id)?.label ?? id;
}
