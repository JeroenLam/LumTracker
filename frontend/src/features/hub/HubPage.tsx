import { useState, type ReactNode } from "react";
import { Link, Navigate } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { PageTitle } from "@/components/PageTitle";
import { Spinner } from "@/components/Spinner";
import { initialSince } from "@/features/calendar/lastVisit";
import { useModuleHome } from "@/features/home/api";
import { useGames, usePlayers, usePlays } from "@/features/games/api";
import { useLibraryStats } from "@/features/library/api";
import { moduleHome } from "@/modules/useCurrentModule";
import { useModules, type ModuleState } from "@/modules/useModules";
import { MODULES } from "@/modules/registry";

const card =
  "flex flex-col gap-3 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900";

/** One module's card: a title that opens its home, a short summary and the rest of the card. */
function ModuleCard({ module, children }: { module: ModuleState; children: ReactNode }) {
  const Icon = module.icon;
  const home = moduleHome(module);
  return (
    <section aria-labelledby={`hub-${module.id}`} className={card} data-testid={`hub-card-${module.id}`}>
      <div className="flex items-center gap-2">
        <Icon width={22} height={22} className="text-brand-600 dark:text-brand-500" />
        <h2 id={`hub-${module.id}`} className="text-lg font-semibold">
          <Link to={home} className="hover:underline">
            {module.label}
          </Link>
        </h2>
      </div>
      {children}
      <Link to={home} className="mt-auto text-sm font-medium text-brand-600 underline dark:text-brand-500">
        Open {module.label}
      </Link>
    </section>
  );
}

const NOUN: Record<string, { now: string }> = {
  watch: { now: "Watching now" },
  read: { now: "Reading now" },
};

/** Anime, movies and series, or manga and books: the library counts and what is in progress. */
function MediaSummary({ module, since }: { module: ModuleState; since: string }) {
  const stats = useLibraryStats(module.id);
  const home = useModuleHome(module.id, since);
  if (stats.isPending || home.isPending) return <Spinner label={`Loading ${module.label}`} />;
  if (stats.isError) return <ErrorMessage error={stats.error} />;
  if (home.isError) return <ErrorMessage error={home.error} />;
  const current = stats.data.by_status.current ?? 0;
  const now = home.data.continue.slice(0, 2).map((i) => i.entry.media.title);
  return (
    <ModuleCard module={module}>
      <p className="text-sm text-slate-600 dark:text-slate-400">
        <span data-testid="hub-total">{stats.data.total}</span> titles
        <span aria-hidden="true"> · </span>
        <span data-testid="hub-current">{current}</span> in progress
      </p>
      <p className="text-sm">
        <span className="text-slate-500 dark:text-slate-400">{NOUN[module.id]?.now ?? "Now"}: </span>
        {now.length > 0 ? now.join(", ") : <span className="text-slate-500 dark:text-slate-400">nothing right now</span>}
      </p>
    </ModuleCard>
  );
}

/** Board games: the counts of games, players and plays, and the last play. */
function GamesSummary({ module }: { module: ModuleState }) {
  const games = useGames({ limit: 1 });
  const players = usePlayers();
  const plays = usePlays({ limit: 1 });
  if (games.isPending || players.isPending || plays.isPending) return <Spinner label="Loading Games" />;
  if (games.isError) return <ErrorMessage error={games.error} />;
  if (players.isError) return <ErrorMessage error={players.error} />;
  if (plays.isError) return <ErrorMessage error={plays.error} />;
  const last = plays.data.items[0];
  return (
    <ModuleCard module={module}>
      <p className="text-sm text-slate-600 dark:text-slate-400">
        <span data-testid="hub-games">{games.data.total}</span> games
        <span aria-hidden="true"> · </span>
        <span data-testid="hub-players">{players.data.length}</span> players
        <span aria-hidden="true"> · </span>
        <span data-testid="hub-plays">{plays.data.total}</span> plays
      </p>
      <p className="text-sm">
        <span className="text-slate-500 dark:text-slate-400">Last play: </span>
        {last ? (
          <>
            {last.game_name} ·{" "}
            <time dateTime={last.played_at}>
              {new Date(last.played_at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}
            </time>
          </>
        ) : (
          <span className="text-slate-500 dark:text-slate-400">no plays yet</span>
        )}
      </p>
    </ModuleCard>
  );
}

/**
 * The hub: one card per enabled module with its counts and what is going on. Shown as the start
 * page when the user picked it (Settings > General); with fewer than two modules it has nothing
 * to link, so it opens the one module instead.
 */
export function HubPage() {
  const { enabledModules, isPending } = useModules();
  const [since] = useState(() => initialSince(new Date()));
  if (isPending) return <Spinner label="Loading modules" />;
  if (enabledModules.length < 2) {
    return <Navigate to={moduleHome(enabledModules[0] ?? MODULES[0]!)} replace />;
  }
  return (
    <section className="space-y-4">
      <PageTitle>Hub</PageTitle>
      <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {enabledModules.map((m) => (
          <li key={m.id} className="flex">
            <div className="flex w-full flex-col">
              {m.id === "games" ? <GamesSummary module={m} /> : <MediaSummary module={m} since={since} />}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
