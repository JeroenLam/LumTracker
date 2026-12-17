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
  useMergePlayer,
  usePlayers,
  useUpdatePlayer,
  type Player,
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

function PlayerRow({ player, others }: { player: Player; others: Player[] }) {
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
        <span className="text-sm text-slate-500">{playCount(player.play_count)}</span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Link to={mp(`/players/${player.id}/stats`)} className={secondary} aria-label={`Stats for ${player.name}`}>
          Stats
        </Link>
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
  const create = useCreatePlayer();
  const [name, setName] = useState("");
  const list = players.data ?? [];

  return (
    <section className="space-y-4">
      <PageTitle>Players</PageTitle>
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate({ name: name.trim() }, { onSuccess: () => setName("") });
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
        <ul aria-label="Players" className="grid gap-3 lg:grid-cols-2">
          {list.map((p) => (
            <PlayerRow key={p.id} player={p} others={(all.data ?? list).filter((o) => o.id !== p.id)} />
          ))}
        </ul>
      )}
      <GroupsSection />
    </section>
  );
}
