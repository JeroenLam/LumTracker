import { useState } from "react";
import { Link } from "react-router-dom";
import { mediaType } from "@/config/mediaTypes";
import type { EntryPatch } from "@/features/library/api";
import { BehindBadge } from "@/features/library/ReleaseBadges";
import { behindCount } from "@/features/library/release";
import type { Group } from "./api";
import { MemberControls } from "./MemberControls";
import { GroupProgress } from "./ProgressBar";
import type { ViewMode } from "@/features/library/useViewMode";

/** A group collapsed into one library card; expands to its members with their labels. */
export function GroupCard({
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
  const [open, setOpen] = useState(false);
  const panelId = `group-${group.id}-members`;
  const years = group.members
    .map((m) => m.entry.media.year)
    .filter((y): y is number => typeof y === "number");
  const groupYear = years.length > 0 ? Math.min(...years) : null;
  const behind = group.members.reduce(
    (sum, m) => sum + behindCount(m.entry),
    0,
  );
  const hidden = group.member_count - group.members.length;
  const cover = group.cover_url ? (
    <img
      src={group.cover_url}
      alt=""
      loading="lazy"
      decoding="async"
      width={200}
      height={300}
      className="h-full w-full object-cover"
    />
  ) : (
    <div
      aria-hidden="true"
      className="flex h-full w-full items-center justify-center bg-slate-200 text-2xl font-semibold text-slate-400 dark:bg-slate-800"
    >
      {group.name.charAt(0).toUpperCase()}
    </div>
  );
  const summary = (
    <>
      <Link
        to={`/groups/${group.id}`}
        className="line-clamp-2 font-medium hover:text-brand-600 focus-visible:underline dark:hover:text-brand-500"
      >
        {group.name}
      </Link>
      <p className="text-sm text-slate-500">
        {groupYear && `${groupYear} · `}
        {group.member_count} {group.member_count === 1 ? "entry" : "entries"} ·{" "}
        {group.completed_members} completed
      </p>
      {behind > 0 && (
        <div className="flex">
          <BehindBadge count={behind} />
        </div>
      )}
      <GroupProgress
        label={`Progress of ${group.name}`}
        done={group.completed_units}
        total={group.total_units}
        unknown={group.unknown_total_members}
      />
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen(!open)}
        className="self-start text-sm text-brand-600 underline dark:text-brand-500"
      >
        {open ? "Hide members" : "Show members"}
      </button>
    </>
  );
  const members = open && (
    <ol
      id={panelId}
      aria-label={`Members of ${group.name}`}
      className="col-span-full space-y-2 border-t border-slate-200 pt-2 text-sm dark:border-slate-800"
    >
      {group.members.map((m) => (
        <li
          key={m.entry.id}
          className="flex flex-col gap-1 rounded-md border border-slate-100 p-2 dark:border-slate-800"
        >
          <div className="flex flex-wrap items-baseline gap-x-2">
            <span className="min-w-14 text-xs font-medium uppercase tracking-wide text-slate-500">
              {m.label ?? mediaType(m.entry.media.media_type).label}
            </span>
            <Link
              to={`/media/${m.entry.media.id}`}
              className="font-medium hover:text-brand-600 dark:hover:text-brand-500"
            >
              {m.entry.media.title}
            </Link>
          </div>
          <MemberControls
            groupId={group.id}
            entry={m.entry}
            readOnly={readOnly}
            onUpdate={onUpdate}
          />
        </li>
      ))}
      {hidden > 0 && (
        <li className="text-xs text-slate-500">
          {hidden} more not matching the filters
        </li>
      )}
    </ol>
  );

  if (view === "list") {
    return (
      <li
        aria-label={`Group ${group.name}`}
        className="grid grid-cols-[auto_1fr] gap-3 rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900"
      >
        <div className="h-20 w-14 overflow-hidden rounded">{cover}</div>
        <div className="flex min-w-0 flex-col gap-1">{summary}</div>
        {members}
      </li>
    );
  }
  return (
    <li
      aria-label={`Group ${group.name}`}
      className={`flex flex-col overflow-hidden rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900 ${
        open ? "col-span-2" : ""
      }`}
    >
      <div className="relative aspect-[2/3] w-full">
        {cover}
        <span className="absolute left-2 top-2 rounded bg-brand-600 px-1.5 py-0.5 text-xs text-white">
          Group
        </span>
      </div>
      <div className="flex flex-1 flex-col gap-2 p-3">{summary}</div>
      {open && <div className="px-3 pb-3">{members}</div>}
    </li>
  );
}
