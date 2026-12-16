import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { PageTitle } from "@/components/PageTitle";
import { Spinner } from "@/components/Spinner";
import { useModulePath } from "@/modules/useCurrentModule";
import { NotFoundPage } from "@/pages/NotFoundPage";
import {
  useArchiveGame,
  useDeleteGame,
  useGame,
  usePlays,
  useRefreshBgg,
  useRefreshSteam,
  useUpdateGame,
  type Game,
} from "./api";
import { BggAttribution, SteamAttribution } from "./Attribution";
import { formatDate, playCount, playerRange } from "./format";
import { GameForm } from "./GameForm";
import { GameCover } from "./GamesLibraryPage";
import { KindBadge } from "./KindBadge";
import { Pager } from "./Pager";
import { PlayItem } from "./PlayItem";
import { danger, hint, primary, secondary } from "./ui";

const PAGE_SIZE = 20;

function Details({ game }: { game: Game }) {
  const facts = [
    game.year !== null ? ["Year", String(game.year)] : null,
    playerRange(game) ? ["Players", playerRange(game)] : null,
    game.playing_time_minutes !== null ? ["Playing time", `${game.playing_time_minutes} min`] : null,
    game.weight !== null ? ["Weight", `${game.weight.toFixed(1)} / 5`] : null,
    game.designers.length ? ["Designers", game.designers.join(", ")] : null,
    game.categories.length ? ["Categories", game.categories.join(", ")] : null,
    ["Plays", `${game.play_count}${game.last_played_at ? ` (last ${formatDate(game.last_played_at)})` : ""}`],
    ["My wins", `${game.my_wins} of ${game.my_play_count} ${game.my_play_count === 1 ? "play" : "plays"}`],
  ].filter((f): f is string[] => f !== null);
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
      {facts.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-slate-500">{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** One game: details, its play history and the actions (log a play, edit, archive, delete). */
export function GamePage() {
  const mp = useModulePath();
  const navigate = useNavigate();
  const id = Number(useParams().id);
  const [params, setParams] = useSearchParams();
  const offset = Math.max(0, Number(params.get("offset")) || 0);
  const game = useGame(id);
  const plays = usePlays({ gameId: id, limit: PAGE_SIZE, offset });
  const update = useUpdateGame();
  const archive = useArchiveGame();
  const remove = useDeleteGame();
  const refresh = useRefreshBgg();
  const refreshSteam = useRefreshSteam();
  const [editing, setEditing] = useState(false);

  if (!Number.isInteger(id) || id < 1) return <NotFoundPage />;
  if (game.isPending) return <Spinner label="Loading game" />;
  if (game.isError) {
    return game.error instanceof ApiError && game.error.status === 404 ? (
      <NotFoundPage />
    ) : (
      <ErrorMessage error={game.error} />
    );
  }
  const g = game.data;
  const hasPlays = g.play_count > 0;

  return (
    <section className="space-y-4">
      <div className="flex gap-4">
        <GameCover game={g} className="size-28 shrink-0 rounded-lg sm:size-36" />
        <div className="min-w-0 flex-1 space-y-2">
          <PageTitle>{g.name}</PageTitle>
          <KindBadge kind={g.kind} />
          {g.archived && <span className="rounded bg-slate-100 px-1.5 text-xs dark:bg-slate-800">Archived</span>}
          <Details game={g} />
        </div>
      </div>

      {g.bgg_id !== null && (
        <div className="space-y-1">
          <a
            href={`https://boardgamegeek.com/boardgame/${g.bgg_id}`}
            target="_blank"
            rel="noopener noreferrer"
            className="text-sm text-brand-600 hover:underline dark:text-brand-500"
          >
            View on BoardGameGeek
          </a>
          <BggAttribution />
        </div>
      )}
      {g.steam_app_id !== null && (
        <div className="space-y-1">
          <a
            href={`https://store.steampowered.com/app/${g.steam_app_id}/`}
            target="_blank"
            rel="noopener noreferrer"
            className="text-sm text-brand-600 hover:underline dark:text-brand-500"
          >
            View on Steam
          </a>
          <SteamAttribution />
        </div>
      )}
      {g.notes && <p className="whitespace-pre-line text-sm">{g.notes}</p>}

      <div className="flex flex-wrap gap-2">
        <Link to={`${mp("/plays/new")}?game=${g.id}`} className={primary}>
          Log a play
        </Link>
        <button type="button" className={secondary} onClick={() => setEditing((v) => !v)} aria-expanded={editing}>
          Edit game
        </button>
        <button
          type="button"
          className={secondary}
          disabled={archive.isPending}
          onClick={() => archive.mutate({ id: g.id, archive: !g.archived })}
        >
          {g.archived ? "Unarchive" : "Archive"}
        </button>
        {g.bgg_id !== null && (
          <button type="button" className={secondary} disabled={refresh.isPending} onClick={() => refresh.mutate(g.id)}>
            Refresh from BoardGameGeek
          </button>
        )}
        {g.steam_app_id !== null && (
          <button type="button" className={secondary} disabled={refreshSteam.isPending} onClick={() => refreshSteam.mutate(g.id)}>
            Refresh from Steam
          </button>
        )}
        <button
          type="button"
          className={danger}
          disabled={hasPlays || remove.isPending}
          onClick={() => {
            if (window.confirm(`Delete the game "${g.name}"?`)) {
              remove.mutate(g.id, { onSuccess: () => void navigate(mp("/library"), { replace: true }) });
            }
          }}
        >
          Delete game
        </button>
      </div>
      <p className={hint}>
        {hasPlays
          ? `A game with plays cannot be deleted, so its history is not lost by accident. Archive it instead to hide it from the list (${playCount(g.play_count)} recorded).`
          : "A game without plays can be deleted. Once it has plays, archive it instead."}
      </p>
      {[archive, remove, refresh, refreshSteam].map((m, i) => m.isError && <ErrorMessage key={i} error={m.error} />)}

      {editing && (
        <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
          <GameForm
            initial={g}
            submitLabel="Save game"
            pending={update.isPending}
            error={update.error}
            onSubmit={(body) => update.mutate({ id: g.id, body }, { onSuccess: () => setEditing(false) })}
            onCancel={() => setEditing(false)}
          />
        </div>
      )}

      <h2 className="text-lg font-semibold">Play history</h2>
      {plays.isPending ? (
        <Spinner label="Loading plays" />
      ) : plays.isError ? (
        <ErrorMessage error={plays.error} />
      ) : plays.data.items.length === 0 ? (
        <p className="text-slate-500">No plays of this game yet.</p>
      ) : (
        <ul aria-label="Plays" className="space-y-2">
          {plays.data.items.map((p) => (
            <PlayItem key={p.id} play={p} showGame={false} />
          ))}
        </ul>
      )}
      {plays.data && (
        <Pager
          total={plays.data.total}
          limit={PAGE_SIZE}
          offset={offset}
          onOffset={(o) => setParams(o ? { offset: String(o) } : {}, { replace: true })}
        />
      )}
    </section>
  );
}
