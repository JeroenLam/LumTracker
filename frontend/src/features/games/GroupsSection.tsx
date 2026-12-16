import { useState } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import {
  useCreateGroup,
  useDeleteGroup,
  useGroups,
  useUpdateGroup,
  type PlayGroup,
} from "./api";
import { Swatch } from "./Swatch";
import { card, danger, field, hint, primary, secondary } from "./ui";

const DEFAULT_COLOUR = "#6366f1";

function GroupRow({ group }: { group: PlayGroup }) {
  const update = useUpdateGroup();
  const remove = useDeleteGroup();
  const [name, setName] = useState<string | null>(null);
  const error = update.error ?? remove.error;

  return (
    <li className={`${card} space-y-2`}>
      <div className="flex flex-wrap items-center gap-3">
        <Swatch colour={group.colour} />
        {name === null ? (
          <p className="min-w-0 flex-1 truncate font-medium">
            {group.name}
            {group.archived && <span className="ml-2 rounded bg-slate-100 px-1.5 text-xs dark:bg-slate-800">Archived</span>}
          </p>
        ) : (
          <form
            className="flex min-w-0 flex-1 gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              update.mutate({ id: group.id, body: { name: name.trim() } }, { onSuccess: () => setName(null) });
            }}
          >
            <input
              aria-label={`New name for the group ${group.name}`}
              value={name}
              maxLength={64}
              autoFocus
              onChange={(e) => setName(e.target.value)}
              className={`${field} min-w-0 flex-1`}
            />
            <button type="submit" className={primary} disabled={!name.trim() || update.isPending}>
              Save
            </button>
            <button type="button" className={secondary} onClick={() => setName(null)}>
              Cancel
            </button>
          </form>
        )}
        <span className="text-sm text-slate-500">
          {group.play_count} {group.play_count === 1 ? "play" : "plays"}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex min-h-11 items-center gap-2 text-sm">
          Colour
          <input
            type="color"
            aria-label={`Colour of the group ${group.name}`}
            value={group.colour ?? DEFAULT_COLOUR}
            onChange={(e) => update.mutate({ id: group.id, body: { colour: e.target.value } })}
            className="h-11 w-12 cursor-pointer rounded border border-slate-300 bg-transparent dark:border-slate-700"
          />
        </label>
        {group.colour && (
          <button
            type="button"
            className={secondary}
            onClick={() => update.mutate({ id: group.id, body: { colour: null } })}
          >
            Clear colour
          </button>
        )}
        <button
          type="button"
          className={secondary}
          onClick={() => setName(group.name)}
          aria-label={`Rename the group ${group.name}`}
        >
          Rename
        </button>
        <button
          type="button"
          className={secondary}
          disabled={update.isPending}
          onClick={() => update.mutate({ id: group.id, body: { archived: !group.archived } })}
          aria-label={`${group.archived ? "Unarchive" : "Archive"} the group ${group.name}`}
        >
          {group.archived ? "Unarchive" : "Archive"}
        </button>
        <button
          type="button"
          className={danger}
          disabled={remove.isPending}
          aria-label={`Delete the group ${group.name}`}
          onClick={() => {
            if (
              window.confirm(
                `Delete the group "${group.name}"? Its plays are kept and become untagged.`,
              )
            ) {
              remove.mutate(group.id);
            }
          }}
        >
          Delete
        </button>
      </div>
      <p className={hint}>
        A group keeps its plays apart in the statistics. A player can be in several groups. Deleting a
        group keeps its plays, which then belong to no group.
      </p>
      {error != null && <ErrorMessage error={error} />}
    </li>
  );
}

/** Play groups (for example two friend groups): create, rename, colour, archive and delete. */
export function GroupsSection() {
  const [showArchived, setShowArchived] = useState(false);
  const groups = useGroups(showArchived ? "include" : "exclude");
  const create = useCreateGroup();
  const [name, setName] = useState("");
  const [colour, setColour] = useState<string | null>(null);
  const list = groups.data ?? [];

  return (
    <section aria-labelledby="groups-h" className="space-y-4">
      <h2 id="groups-h" className="text-lg font-semibold">
        Groups
      </h2>
      <p className={hint}>
        Play groups keep win rates apart, for example for two different friend groups. Log each play in
        its group from the play form.
      </p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (!name.trim()) return;
          create.mutate(
            { name: name.trim(), colour },
            {
              onSuccess: () => {
                setName("");
                setColour(null);
              },
            },
          );
        }}
      >
        <label className="flex min-w-0 flex-col gap-1 text-sm">
          New group name
          <input
            aria-label="New group name"
            placeholder="New group name"
            value={name}
            maxLength={64}
            onChange={(e) => setName(e.target.value)}
            className={`${field} min-w-0 flex-1 sm:max-w-xs`}
          />
        </label>
        <label className="flex min-h-11 items-center gap-2 text-sm">
          Colour
          <input
            type="color"
            aria-label="Colour of the new group"
            value={colour ?? DEFAULT_COLOUR}
            onChange={(e) => setColour(e.target.value)}
            className="h-11 w-12 cursor-pointer rounded border border-slate-300 bg-transparent dark:border-slate-700"
          />
        </label>
        {colour && (
          <button type="button" className={secondary} onClick={() => setColour(null)}>
            No colour
          </button>
        )}
        <button type="submit" className={primary} disabled={!name.trim() || create.isPending}>
          Add group
        </button>
      </form>
      {create.isError && <ErrorMessage error={create.error} />}
      <label className="flex min-h-11 items-center gap-2 text-sm">
        <input
          type="checkbox"
          className="size-5"
          checked={showArchived}
          onChange={(e) => setShowArchived(e.target.checked)}
        />
        Show archived groups
      </label>
      {groups.isPending ? (
        <Spinner label="Loading groups" />
      ) : groups.isError ? (
        <ErrorMessage error={groups.error} />
      ) : list.length === 0 ? (
        <p className="text-slate-500">No groups yet.</p>
      ) : (
        <ul aria-label="Groups" className="grid gap-3 lg:grid-cols-2">
          {list.map((g) => (
            <GroupRow key={g.id} group={g} />
          ))}
        </ul>
      )}
    </section>
  );
}
