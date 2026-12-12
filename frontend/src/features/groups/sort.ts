import type { Group } from "./api";

export type GroupSort =
  | "name"
  | "updated"
  | "progress"
  | "progress_asc"
  | "size";

export const GROUP_SORTS: { value: GroupSort; label: string }[] = [
  { value: "name", label: "Name (A-Z)" },
  { value: "updated", label: "Recently updated" },
  { value: "progress", label: "Most complete" },
  { value: "progress_asc", label: "Least complete" },
  { value: "size", label: "Most entries" },
];

/** Completed share of the known total; groups with an unknown total sort as 0. */
function fraction(g: Group): number {
  return g.total_units > 0 ? g.completed_units / g.total_units : 0;
}

/** A sorted copy of ``groups``; ties fall back to the name so the order is stable. */
export function sortGroups(groups: Group[], sort: GroupSort): Group[] {
  const byName = (a: Group, b: Group) =>
    a.name.localeCompare(b.name, undefined, { sensitivity: "base" });
  const compare: Record<GroupSort, (a: Group, b: Group) => number> = {
    name: byName,
    updated: (a, b) => b.updated_at.localeCompare(a.updated_at) || byName(a, b),
    progress: (a, b) => fraction(b) - fraction(a) || byName(a, b),
    progress_asc: (a, b) => fraction(a) - fraction(b) || byName(a, b),
    size: (a, b) => b.member_count - a.member_count || byName(a, b),
  };
  return [...groups].sort(compare[sort]);
}
