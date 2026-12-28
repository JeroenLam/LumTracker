import { useState } from "react";
import { Link } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { PageTitle } from "@/components/PageTitle";
import { Sheet } from "@/components/Sheet";
import { Spinner } from "@/components/Spinner";
import { useModulePath } from "@/modules/useCurrentModule";
import {
  useCreatePlayer,
  useDeletePlayer,
  useGroups,
  useMergePlayer,
  usePlayers,
  useUpdatePlayer,
  type Player,
  type PlayGroup,
} from "./api";
import { GroupsSection } from "./GroupsSection";
import { playCount } from "./format";
import { Swatch } from "./Swatch";

export { Swatch };
import { card, danger, field, hint, primary, secondary } from "./ui";

function MergeDialog({ player, others, onClose }: { player: Player; others: Player[]; onClose: () => void }) {
  const merge = useMergePlayer();
  const [target, setTarget] = useState<number | "">("");
  return (
    <Sheet title={`Merge ${player.name}`} onClose={onClose}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (target !== "") merge.mutate({ id: player.id, intoId: target }, { onSuccess: onClose });
        }}
      >
        <p className={hint}>
          All results of {player.name} move to the player you choose and {player.name} is deleted. When both
          took part in the same play, their two results become one. This cannot be undone.
        </p>
        <label className="flex flex-col gap-1 text-sm">
          Merge into
          <select value={target} onChange={(e) => setTarget(e.target.value ? Number(e.target.value) : "")} className={field}>
            <option value="">Choose a player</option>
            {others.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
                {o.is_me ? " (me)" : ""}
              </option>
            ))}
          </select>
        </label>
        {merge.isError && <ErrorMessage error={merge.error} />}
        <div className="flex gap-2">
          <button type="submit" className={primary} disabled={target === "" || merge.isPending}>
            Merge players
          </button>
          <button type="button" className={secondary} onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Sheet>
  );
}

/** Options for a group select: the active groups, plus the player's own group even when archived. */
function groupOptions(groups: PlayGroup[], current: number | null | undefined) {
  return groups.filter((g) => !g.archived || g.id === current);
}

/** The player's group tag, changed by PATCH; "None" sends null. */
function GroupPicker({ player, groups }: { player: Player; groups: PlayGroup[] }) {
  const update = useUpdatePlayer();
  return (
    <label className="flex min-h-11 items-center gap-2 text-sm">
      Group
      <select
        aria-label={`Group of ${player.name}`}
        value={player.group_id ?? ""}
        disabled={update.isPending}
        onChange={(e) =>
          update.mutate({ id: player.id, body: { group_id: e.target.value ? Number(e.target.value) : null } })
        }
        className={field}
      >
        <option value="">None</option>
        {groupOptions(groups, player.group_id).map((g) => (
          <option key={g.id} value={g.id}>
            {g.name}
            {g.archived ? " (archived)" : ""}
          </option>
        ))}
      </select>
    </label>
  );
}

function PlayerRow({ player, others, groups }: { player: Player; others: Player[]; groups: PlayGroup[] }) {
  const mp = useModulePath();
  const update = useUpdatePlayer();
  const remove = useDeletePlayer();
  const [name, setName] = useState<string | null>(null);
  const [merging, setMerging] = useState(false);
  const canDelete = !player.is_me && player.play_count === 0;
  const error = update.error ?? remove.error;

  return (
    <li className={`${card} space-y-2`}>
      <div className="flex flex-wrap items-center gap-3">
        <Swatch colour={player.colour} />
        {name === null ? (
          <p className="min-w-0 flex-1 truncate font-medium">
            <Link to={`${mp("/plays/new")}?player=${player.id}`} className="hover:text-brand-600 dark:hover:text-brand-500">
              {player.name}
            </Link>
            {player.is_me && <span className="ml-2 rounded bg-brand-50 px-1.5 text-xs text-brand-700">Me</span>}
            {player.archived && <span className="ml-2 rounded bg-slate-100 px-1.5 text-xs dark:bg-slate-800">Archived</span>}
          </p>
        ) : (
          <form
            className="flex min-w-0 flex-1 gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              update.mutate({ id: player.id, body: { name: name.trim() } }, { onSuccess: () => setName(null) });
            }}
          >
            <input
              aria-label={`New name for ${player.name}`}
              value={name}
              maxLength={128}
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
        {player.group_id != null && (
          <span className="flex items-center gap-1.5 text-sm" data-testid="player-group-tag">
            <Swatch colour={groups.find((g) => g.id === player.group_id)?.colour ?? null} />
            {player.group_name ?? groups.find((g) => g.id === player.group_id)?.name}
          </span>
        )}
        <span className="text-sm text-slate-500">{playCount(player.play_count)}</span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Link to={mp(`/players/${player.id}/stats`)} className={secondary} aria-label={`Stats for ${player.name}`}>
          Stats
        </Link>
        <GroupPicker player={player} groups={groups} />
        <label className="flex min-h-11 items-center gap-2 text-sm">
          Colour
          <input
            type="color"
            aria-label={`Colour of ${player.name}`}
            value={player.colour ?? "#6366f1"}
            onChange={(e) => update.mutate({ id: player.id, body: { colour: e.target.value } })}
            className="h-11 w-12 cursor-pointer rounded border border-slate-300 bg-transparent dark:border-slate-700"
          />
        </label>
        {player.colour && (
          <button type="button" className={secondary} onClick={() => update.mutate({ id: player.id, body: { colour: null } })}>
            Clear colour
          </button>
        )}
        <button type="button" className={secondary} onClick={() => setName(player.name)} aria-label={`Rename ${player.name}`}>
          Rename
        </button>
        {!player.is_me && (
          <>
            <button
              type="button"
              className={secondary}
              disabled={update.isPending}
              onClick={() => update.mutate({ id: player.id, body: { archived: !player.archived } })}
              aria-label={`${player.archived ? "Unarchive" : "Archive"} ${player.name}`}
            >
              {player.archived ? "Unarchive" : "Archive"}
            </button>
            <button type="button" className={secondary} onClick={() => setMerging(true)} aria-label={`Merge ${player.name}`}>
              Merge
            </button>
            <button
              type="button"
              className={danger}
              disabled={!canDelete || remove.isPending}
              aria-label={`Delete ${player.name}`}
              onClick={() => {
                if (window.confirm(`Delete the player "${player.name}"?`)) remove.mutate(player.id);
              }}
            >
              Delete
            </button>
          </>
        )}
      </div>
      {player.is_me && <p className={hint}>This is you. It cannot be archived, merged away or deleted.</p>}
      {!player.is_me && !canDelete && (
        <p className={hint}>A player with plays cannot be deleted; archive it to hide it from new plays.</p>
      )}
      {error != null && <ErrorMessage error={error} />}
      {merging && <MergeDialog player={player} others={others} onClose={() => setMerging(false)} />}
    </li>
  );
}

/** Everyone you play with: counts, add, rename, colour, archive, merge and delete. */
export function PlayersPage() {
  const [showArchived, setShowArchived] = useState(false);
  const players = usePlayers(showArchived ? "include" : "exclude");
  // Merge targets: every player, archived too, so a duplicate can be folded into an archived one.
  const all = usePlayers("include");
  // Every group, archived too, so a player tagged with an archived group still shows its name.
  const groups = useGroups("include");
  const create = useCreatePlayer();
  const [name, setName] = useState("");
  const [group, setGroup] = useState<number | "">("");
  const list = players.data ?? [];

  return (
    <section className="space-y-4">
      <PageTitle>Players</PageTitle>
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          const body = group === "" ? { name: name.trim() } : { name: name.trim(), group_id: group };
          create.mutate(body, {
            onSuccess: () => {
              setName("");
              setGroup("");
            },
          });
        }}
      >
        <input
          aria-label="New player name"
          placeholder="New player name"
          value={name}
          maxLength={128}
          onChange={(e) => setName(e.target.value)}
          className={`${field} min-w-0 flex-1 sm:max-w-xs`}
        />
        <label className="flex flex-col gap-1 text-sm">
          Group (optional)
          <select
            value={group}
            onChange={(e) => setGroup(e.target.value ? Number(e.target.value) : "")}
            className={field}
          >
            <option value="">None</option>
            {(groups.data ?? [])
              .filter((g) => !g.archived)
              .map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
          </select>
        </label>
        <button type="submit" className={primary} disabled={!name.trim() || create.isPending}>
          Add player
        </button>
      </form>
      {create.isError && <ErrorMessage error={create.error} />}
      <label className="flex min-h-11 items-center gap-2 text-sm">
        <input type="checkbox" className="size-5" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
        Show archived
      </label>
      {players.isPending ? (
        <Spinner label="Loading players" />
      ) : players.isError ? (
        <ErrorMessage error={players.error} />
      ) : list.length === 0 ? (
        <p className="text-slate-500">No players yet.</p>
      ) : (
        <>
          <p className={hint}>A play gets a group when all its players share one tag.</p>
          <ul aria-label="Players" className="grid gap-3 lg:grid-cols-2">
            {list.map((p) => (
              <PlayerRow
                key={p.id}
                player={p}
                others={(all.data ?? list).filter((o) => o.id !== p.id)}
                groups={groups.data ?? []}
              />
            ))}
          </ul>
        </>
      )}
      <GroupsSection />
    </section>
  );
}
