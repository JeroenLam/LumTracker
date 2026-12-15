import { Link } from "react-router-dom";
import type { EntryPatch } from "@/features/library/api";
import { EntryItem } from "@/features/library/EntryItem";
import { listClass, type ViewMode } from "@/features/library/useViewMode";
import type { Group } from "./api";
import { GroupProgress } from "./ProgressBar";
import { useModulePath } from "@/modules/useCurrentModule";

/**
 * A user group in the library, laid out like a franchise section: a header (name linking to
 * the group page, earliest year, "N of M in your library", aggregate progress) and every member
 * below it as a normal entry card. With filters active only the matching members are listed;
 * the header reads "N of M entries match" (M = all members), else "M entries".
 */
export function GroupSection({
  group,
  view,
  readOnly = false,
  onUpdate,
}: {
  group: Group;
  view: ViewMode;
  readOnly?: boolean;
  onUpdate: (id: number, patch: EntryPatch) => void;
}) {
  const mp = useModulePath();
  const years = group.members
    .map((m) => m.entry.media.year)
    .filter((y): y is number => typeof y === "number");
  const year = years.length > 0 ? Math.min(...years) : null;
  return (
    <section aria-label={`Group ${group.name}`} className="space-y-2">
      <div className="space-y-1">
        <h2 className="text-lg font-semibold">
          <Link
            to={mp(`/groups/${group.id}`)}
            className="hover:text-brand-600 focus-visible:underline dark:hover:text-brand-500"
          >
            {group.name}
          </Link>
          <span className="ml-2 text-sm font-normal text-slate-500">
            {year && `${year} · `}
            {group.members.length === group.member_count
              ? `${group.member_count} ${group.member_count === 1 ? "entry" : "entries"}`
              : `${group.members.length} of ${group.member_count} entries match`}
          </span>
        </h2>
        <div className="max-w-md">
          <GroupProgress
            label={`Progress of ${group.name}`}
            done={group.completed_units}
            total={group.total_units}
            unknown={group.unknown_total_members}
          />
        </div>
      </div>
      <ul aria-label={`Members of ${group.name}`} className={listClass(view)}>
        {group.members.map((m) => (
          <EntryItem
            key={m.entry.id}
            entry={m.entry}
            view={view}
            readOnly={readOnly}
            onUpdate={onUpdate}
          />
        ))}
      </ul>
    </section>
  );
}
