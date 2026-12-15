import { Section } from "@/components/Section";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import {
  useAddMember,
  useCreateGroup,
  useGroups,
  useSuggest,
  type Group,
} from "./api";
import { SuggestList, type Pick } from "./SuggestList";
import { field, primary, secondary } from "./ui";
import { useModulePath } from "@/modules/useCurrentModule";

/**
 * The media page's "Groups" block: which group the item is in, or how to put it in one
 * (existing group, new group, or pre-filled from its franchise). Needs a library entry.
 */
export function GroupsPanel({
  mediaId,
  entryId,
}: {
  mediaId: number;
  entryId: number | null;
}) {
  const mp = useModulePath();
  const groups = useGroups();
  if (entryId === null || !groups.data) return null;
  const current = groups.data.find((g) =>
    g.members.some((m) => m.entry.id === entryId),
  );
  const member = current?.members.find((m) => m.entry.id === entryId);
  return (
    <Section
      id="groups-heading"
      title="Groups"
      className="space-y-3 rounded-lg border border-slate-200 p-4 dark:border-slate-800"
    >
      {current && member ? (
        <p className="text-sm">
          In the group{" "}
          <Link
            to={mp(`/groups/${current.id}`)}
            className="font-medium text-brand-600 underline dark:text-brand-500"
          >
            {current.name}
          </Link>
          {member.label && <> as “{member.label}”</>} ({member.position + 1} of{" "}
          {current.member_count})
        </p>
      ) : (
        <p className="text-sm text-slate-500">Not in a group.</p>
      )}
      <Actions
        mediaId={mediaId}
        entryId={entryId}
        current={current}
        all={groups.data}
      />
    </Section>
  );
}

function Actions({
  mediaId,
  entryId,
  current,
  all,
}: {
  mediaId: number;
  entryId: number;
  current: Group | undefined;
  all: Group[];
}) {
  const [target, setTarget] = useState("");
  const [name, setName] = useState("");
  const [suggesting, setSuggesting] = useState(false);
  const create = useCreateGroup();
  const suggest = useSuggest();
  const addTo = useAddMember(current?.id ?? Number(target));
  const error = create.error ?? suggest.error ?? addTo.error;

  const confirm = async (picks: Pick[]) => {
    try {
      if (current) for (const p of picks) await addTo.mutateAsync(p);
      else
        await create.mutateAsync({
          name: name.trim() || defaultName(suggest.data),
          members: picks,
        });
      setSuggesting(false);
    } catch {
      /* shown below */
    }
  };

  return (
    <div className="space-y-3">
      {error && <ErrorMessage error={error} />}
      {!current && (
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Existing group"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            className={field}
          >
            <option value="">Choose a group</option>
            {all.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={!target || addTo.isPending}
            onClick={() => addTo.mutate({ entry_id: entryId })}
            className={primary}
          >
            Add to group
          </button>
          <span className="text-slate-400">or</span>
          <input
            aria-label="New group name"
            placeholder="New group name"
            value={name}
            maxLength={200}
            onChange={(e) => setName(e.target.value)}
            className={field}
          />
          <button
            type="button"
            disabled={!name.trim() || create.isPending}
            onClick={() =>
              create.mutate({ name, members: [{ entry_id: entryId }] })
            }
            className={secondary}
          >
            Create group
          </button>
        </div>
      )}
      <button
        type="button"
        disabled={suggest.isPending}
        onClick={() => {
          setSuggesting(true);
          suggest.mutate(mediaId);
        }}
        className={secondary}
      >
        Suggest from franchise
      </button>
      {suggesting && suggest.data && (
        <SuggestList
          key={suggest.submittedAt}
          suggestion={suggest.data}
          confirmLabel={
            current
              ? `Add selected to ${current.name}`
              : "Create group from selected"
          }
          busy={create.isPending || addTo.isPending}
          onConfirm={confirm}
        />
      )}
    </div>
  );
}

function defaultName(
  s: { candidates: { entry: { media: { title: string } } }[] } | undefined,
): string {
  return s?.candidates[0]?.entry.media.title ?? "New group";
}
