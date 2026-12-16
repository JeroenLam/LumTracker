import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { FormSheet } from "@/components/FormSheet";
import { PageTitle } from "@/components/PageTitle";
import { Spinner } from "@/components/Spinner";
import { useModulePath } from "@/modules/useCurrentModule";
import { useGames, type ArchivedFilter, type Game, type GameSort } from "./api";
import { AddGame } from "./AddGame";
import { BggAttribution, SteamAttribution } from "./Attribution";
import { formatDate, playCount, playerRange } from "./format";
import { KINDS } from "./kinds";
import { KindBadge } from "./KindBadge";
import { Pager } from "./Pager";
import { field, primary } from "./ui";

const SORTS: { value: GameSort; label: string }[] = [
  { value: "name", label: "Name" },
  { value: "last_played", label: "Last played" },
  { value: "plays", label: "Most played" },
  { value: "year", label: "Year" },
];
const PAGE_SIZE = 24;

export function GameCover({ game, className = "" }: { game: Pick<Game, "image_url" | "name">; className?: string }) {
  return game.image_url ? (
    <img src={game.image_url} alt="" loading="lazy" className={`object-cover ${className}`} />
  ) : (
    <div
      aria-hidden="true"
      className={`flex items-center justify-center bg-slate-100 text-2xl font-semibold text-slate-400 dark:bg-slate-800 ${className}`}
    >
      {game.name.slice(0, 1).toUpperCase()}
    </div>
  );
}

function GameCard({ game }: { game: Game }) {
  const mp = useModulePath();
  const facts = [game.year, playerRange(game)].filter(Boolean).join(" - ");
  return (
    <li className="flex gap-3 rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
      <GameCover game={game} className="size-20 shrink-0 rounded-md" />
      <div className="min-w-0 flex-1 space-y-0.5">
        <div className="flex min-w-0 items-center gap-2">
          <Link to={mp(`/${game.id}`)} className="block min-w-0 truncate font-medium hover:text-brand-600 dark:hover:text-brand-500">
            {game.name}
          </Link>
          <KindBadge kind={game.kind} className="shrink-0" />
        </div>
        {facts && <p className="text-sm text-slate-500">{facts}</p>}
        <p className="text-sm">
          {playCount(game.play_count)}
          {game.last_played_at && <span className="text-slate-500"> - last {formatDate(game.last_played_at)}</span>}
        </p>
        <p className="text-sm text-slate-500">
          My wins: {game.my_wins}
          {game.archived && <span className="ml-2 rounded bg-slate-100 px-1.5 text-xs dark:bg-slate-800">Archived</span>}
        </p>
      </div>
    </li>
  );
}

/** The games grid: search, sort, archived toggle, pagination and the Add game flow. */
export function GamesLibraryPage() {
  const mp = useModulePath();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [adding, setAdding] = useState(false);
  const q = params.get("q") ?? "";
  const sortParam = params.get("sort");
  const sort: GameSort = SORTS.some((s) => s.value === sortParam) ? (sortParam as GameSort) : "name";
  const archived: ArchivedFilter = params.get("archived") === "include" ? "include" : "exclude";
  const kindParam = params.get("kind");
  const kind = KINDS.find((k) => k.value === kindParam)?.value;
  const offset = Math.max(0, Number(params.get("offset")) || 0);
  const games = useGames({ q, sort, archived, kind, limit: PAGE_SIZE, offset });

  function set(change: Record<string, string | null>) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(change)) {
          if (v === null || v === "") next.delete(k);
          else next.set(k, v);
        }
        return next;
      },
      { replace: true },
    );
  }

  const items = games.data?.items ?? [];
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <PageTitle>Games</PageTitle>
        <button type="button" className={`${primary} ml-auto`} onClick={() => setAdding((v) => !v)} aria-expanded={adding}>
          Add game
        </button>
      </div>

      {adding && (
        <FormSheet title="Add game" onClose={() => setAdding(false)}>
          <div className="rounded-lg border border-slate-200 p-3 max-md:border-0 max-md:p-0 dark:border-slate-800">
            <AddGame
              onDone={(id) => {
                setAdding(false);
                void navigate(mp(`/${id}`));
              }}
            />
          </div>
        </FormSheet>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <input
          type="search"
          aria-label="Search games"
          placeholder="Search games"
          value={q}
          onChange={(e) => set({ q: e.target.value, offset: null })}
          className={`${field} min-w-0 flex-1 sm:max-w-xs`}
        />
        <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
          Sort by
          <select
            aria-label="Sort games"
            value={sort}
            onChange={(e) => set({ sort: e.target.value === "name" ? null : e.target.value, offset: null })}
            className={field}
          >
            {SORTS.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
          Kind
          <select
            aria-label="Filter by kind"
            value={kind ?? ""}
            onChange={(e) => set({ kind: e.target.value || null, offset: null })}
            className={field}
          >
            <option value="">All kinds</option>
            {KINDS.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
        </label>
        <label className="flex min-h-11 items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="size-5"
            checked={archived === "include"}
            onChange={(e) => set({ archived: e.target.checked ? "include" : null, offset: null })}
          />
          Show archived
        </label>
      </div>

      {games.isPending ? (
        <Spinner label="Loading games" />
      ) : games.isError ? (
        <ErrorMessage error={games.error} />
      ) : items.length === 0 ? (
        <p className="text-slate-500">
          {q || kind
            ? `No games found${q ? ` for "${q}"` : ""}${kind ? ` of kind ${KINDS.find((k) => k.value === kind)?.label}` : ""}.`
            : "No games yet. Use Add game to search BoardGameGeek or add one by hand."}
        </p>
      ) : (
        <ul aria-label="Games" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {items.map((g) => (
            <GameCard key={g.id} game={g} />
          ))}
        </ul>
      )}
      {games.data && (
        <Pager total={games.data.total} limit={PAGE_SIZE} offset={offset} onOffset={(o) => set({ offset: o ? String(o) : null })} />
      )}
      {items.some((g) => g.bgg_id !== null) && <BggAttribution />}
      {items.some((g) => g.steam_app_id !== null) && <SteamAttribution />}
    </section>
  );
}
