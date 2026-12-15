import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { useUpdateEntry } from "@/features/library/api";
import { useOnline } from "@/pwa/useOnline";
import { mediaType } from "@/config/mediaTypes";
import {
  moved,
  useAddMember,
  useEntrySearch,
  useGroups,
  useReorder,
  useSetLabel,
  useSuggest,
  useUpdateGroup,
  type Group,
  type GroupMember,
} from "./api";
import { MemberControls } from "./MemberControls";
import { SuggestList } from "./SuggestList";
import { field, secondary, small } from "./ui";
import { useModulePath } from "@/modules/useCurrentModule";

function LabelInput({
  groupId,
  member,
}: {
  groupId: number;
  member: GroupMember;
}) {
  const setLabel = useSetLabel(groupId);
  const [draft, setDraft] = useState(member.label ?? "");
  const commit = () => {
    const next = draft.trim();
    if (next !== (member.label ?? ""))
      setLabel.mutate({ entryId: member.entry.id, label: next || null });
  };
  return (
    <input
      aria-label={`Label for ${member.entry.media.title}`}
      value={draft}
      placeholder="Label (Season 2, Movie, ...)"
      maxLength={100}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
      className={`${field} w-48`}
    />
  );
}

function MemberPicker({ group }: { group: Group }) {
  const [q, setQ] = useState("");
  const results = useEntrySearch(q);
  const groups = useGroups();
  const add = useAddMember(group.id);
  const taken = new Map<number, string>();
  for (const g of groups.data ?? [])
    for (const m of g.members) taken.set(m.entry.id, g.name);
  return (
    <div className="space-y-2">
      <input
        type="search"
        aria-label="Search your library"
        placeholder="Search your library to add entries"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        className={`${field} w-full max-w-md`}
      />
      {add.isError && <ErrorMessage error={add.error} />}
      {q.trim() && results.data && (
        <ul aria-label="Search results" className="space-y-1 text-sm">
          {results.data.items.length === 0 && (
            <li className="text-slate-500">Nothing in your library matches.</li>
          )}
          {results.data.items.map((e) => {
            const where = taken.get(e.id);
            return (
              <li key={e.id} className="flex items-center gap-2">
                <span className="min-w-0 flex-1">
                  {e.media.title}
                  <span className="ml-2 text-slate-500">
                    {mediaType(e.media.media_type).label}
                  </span>
                  {where && (
                    <span className="ml-2 text-xs text-slate-500">
                      in {where}
                    </span>
                  )}
                </span>
                <button
                  type="button"
                  disabled={where !== undefined || add.isPending}
                  aria-label={`Add ${e.media.title}`}
                  onClick={() => add.mutate({ entry_id: e.id })}
                  className={small}
                >
                  Add
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

/** Edit a group: order, labels, cover, rename and membership. */
export function GroupManager({ group }: { group: Group }) {
  const mp = useModulePath();
  const reorder = useReorder(group.id);
  const updateEntry = useUpdateEntry();
  const online = useOnline();
  const update = useUpdateGroup(group.id);
  const suggest = useSuggest();
  const add = useAddMember(group.id);
  const [dragging, setDragging] = useState<number | null>(null);
  const [showSuggest, setShowSuggest] = useState(false);
  // "Hide completed" lives in the URL so a reload or shared link keeps it.
  const [params, setParams] = useSearchParams();
  const hideCompleted = params.get("hide") === "completed";
  const setHideCompleted = (hide: boolean) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (hide) next.set("hide", "completed");
        else next.delete("hide");
        return next;
      },
      { replace: true },
    );
  const ids = group.members.map((m) => m.entry.id);
  // Keep each member's index in the full list: ordering and numbering always refer to it.
  const rows = group.members
    .map((m, idx) => ({ m, idx }))
    .filter(({ m }) => !hideCompleted || m.entry.status !== "completed");
  const completedCount = group.members.filter(
    (m) => m.entry.status === "completed",
  ).length;
  const first = group.members[0];
  const move = (from: number, to: number) =>
    reorder.mutate(moved(ids, from, to));
  const error =
    reorder.error ??
    update.error ??
    suggest.error ??
    add.error ??
    updateEntry.error;

  return (
    <div className="space-y-4">
      {error && <ErrorMessage error={error} />}
      {completedCount > 0 && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <button
            type="button"
            aria-pressed={hideCompleted}
            onClick={() => setHideCompleted(!hideCompleted)}
            className={`${small} ${hideCompleted ? "!bg-brand-600 !text-white" : ""}`}
          >
            {hideCompleted ? "Show completed" : "Hide completed"}
          </button>
          {hideCompleted && (
            <span className="text-slate-500">
              {completedCount} completed{" "}
              {completedCount === 1 ? "entry" : "entries"} hidden
            </span>
          )}
        </div>
      )}
      <ol aria-label="Group members" className="space-y-2">
        {rows.map(({ m, idx: i }, v) => (
          <li
            key={m.entry.id}
            draggable
            onDragStart={() => setDragging(i)}
            onDragOver={(e) => e.preventDefault()}
            onDrop={() => {
              if (dragging !== null && dragging !== i) move(dragging, i);
              setDragging(null);
            }}
            onDragEnd={() => setDragging(null)}
            className={`flex flex-wrap items-center gap-2 rounded-lg border bg-white p-2 dark:bg-slate-900 ${
              dragging === i
                ? "border-brand-500 opacity-60"
                : "border-slate-200 dark:border-slate-800"
            }`}
          >
            <span
              aria-hidden="true"
              title="Drag to reorder"
              className="cursor-grab select-none text-slate-400"
            >
              ⠿
            </span>
            <span className="w-6 text-right text-sm text-slate-500">
              {i + 1}.
            </span>
            <div className="min-w-0 flex-1">
              <Link
                to={mp(`/media/${m.entry.media.id}`)}
                className="font-medium hover:text-brand-600 dark:hover:text-brand-500"
              >
                {m.entry.media.title}
              </Link>
              <span className="ml-2 text-xs text-slate-500">
                {mediaType(m.entry.media.media_type).label}
                {group.cover_media_id === m.entry.media.id && " · cover"}
              </span>
            </div>
            <LabelInput key={m.label ?? ""} groupId={group.id} member={m} />
            <div className="flex gap-1">
              <button
                type="button"
                disabled={v === 0 || reorder.isPending}
                aria-label={`Move ${m.entry.media.title} up`}
                onClick={() => move(i, rows[v - 1]?.idx ?? i)}
                className={small}
              >
                ↑
              </button>
              <button
                type="button"
                disabled={v === rows.length - 1 || reorder.isPending}
                aria-label={`Move ${m.entry.media.title} down`}
                onClick={() => move(i, rows[v + 1]?.idx ?? i)}
                className={small}
              >
                ↓
              </button>
              <button
                type="button"
                disabled={group.cover_media_id === m.entry.media.id}
                aria-label={`Use ${m.entry.media.title} as cover`}
                onClick={() =>
                  update.mutate({ cover_media_id: m.entry.media.id })
                }
                className={small}
              >
                Cover
              </button>
            </div>
            <div className="basis-full pl-8">
              <MemberControls
                groupId={group.id}
                entry={m.entry}
                readOnly={!online}
                onUpdate={(id, patch) => updateEntry.mutate({ id, patch })}
              />
            </div>
          </li>
        ))}
        {group.members.length === 0 && (
          <li className="text-sm text-slate-500">
            This group is empty. Search your library below to add entries.
          </li>
        )}
        {group.members.length > 0 && rows.length === 0 && (
          <li className="text-sm text-slate-500">
            Every entry in this group is completed.
          </li>
        )}
      </ol>

      <section aria-label="Add entries" className="space-y-2">
        <h3 className="font-medium">Add entries</h3>
        <MemberPicker group={group} />
        {first && (
          <div className="space-y-2">
            <button
              type="button"
              disabled={suggest.isPending}
              onClick={() => {
                setShowSuggest(true);
                suggest.mutate(first.entry.media.id);
              }}
              className={secondary}
            >
              Suggest from franchise
            </button>
            {showSuggest && suggest.data && (
              <SuggestList
                key={suggest.submittedAt}
                suggestion={{
                  ...suggest.data,
                  candidates: suggest.data.candidates.filter(
                    (c) => !ids.includes(c.entry.id),
                  ),
                }}
                confirmLabel="Add selected"
                busy={add.isPending}
                onConfirm={async (picks) => {
                  try {
                    for (const p of picks) await add.mutateAsync(p);
                    setShowSuggest(false);
                  } catch {
                    /* the error is shown by the add mutation */
                  }
                }}
              />
            )}
          </div>
        )}
      </section>
    </div>
  );
}
