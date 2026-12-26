import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { PageTitle } from "@/components/PageTitle";
import { Spinner } from "@/components/Spinner";
import { useModulePath } from "@/modules/useCurrentModule";
import type { GameStatsOut } from "./statsApi";
import { StatsFilters } from "./statsParts";
import { carriedSearch } from "./statsQuery";
import { primary, secondary } from "./ui";
import type { StatsView } from "./useStatsView";

/** The stats pages. `players` is the player list and also a player's own page. */
export type StatsTab = "mine" | "games" | "players" | "overall";

const TABS: { id: StatsTab; label: string; path: string }[] = [
  { id: "mine", label: "My stats", path: "/stats" },
  { id: "games", label: "Game stats", path: "/stats/games" },
  { id: "players", label: "Player stats", path: "/stats/players" },
  { id: "overall", label: "Overall", path: "/stats/overall" },
];

/** The tab bar of the stats pages. It keeps the filters of the URL and wraps on a narrow screen. */
export function StatsTabs({ current, search }: { current: StatsTab; search: string }) {
  const mp = useModulePath();
  return (
    <nav aria-label="Stats pages" className="flex flex-wrap gap-1 border-b border-slate-200 dark:border-slate-800">
      {TABS.map((t) => {
        const active = t.id === current;
        return (
          <Link
            key={t.id}
            to={`${mp(t.path)}${search}`}
            aria-current={active ? "page" : undefined}
            className={`inline-flex min-h-11 items-center border-b-2 px-3 text-sm ${
              active
                ? "border-brand-600 font-semibold text-brand-700 dark:border-brand-500 dark:text-brand-500"
                : "border-transparent text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100"
            }`}
          >
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}

/** Shown in place of a page's figures when no play matches (or there are no plays at all). */
export function NoPlays({ filtered, onClear }: { filtered: boolean; onClear: () => void }) {
  const mp = useModulePath();
  return (
    <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
      <p className="text-slate-700 dark:text-slate-300">
        {filtered
          ? "No plays match these filters."
          : "No plays yet. Log your first play to see how you do against everyone you play with."}
      </p>
      <div className="mt-3 flex flex-wrap justify-center gap-2">
        {filtered && (
          <button type="button" className={secondary} onClick={onClear}>
            Clear filters
          </button>
        )}
        <Link to={mp("/plays/new")} className={primary}>
          Log a play
        </Link>
      </div>
    </div>
  );
}

/**
 * The frame of every stats page: the title, the tab bar, the filter bar, then the page body. The
 * body gets the loaded stats; a loading or failed request is shown in its place. A page that loads
 * its own request (not the game stats of the view) passes it as `query`.
 */
export function StatsFrame<T = GameStatsOut>({
  title,
  current,
  view,
  query,
  children,
}: {
  title: string;
  current: StatsTab;
  view: StatsView;
  query?: { data?: T; isError: boolean; error: unknown };
  children: (stats: T) => ReactNode;
}) {
  const { sp, f, filtered, years, games, groups, setParam, clear } = view;
  const source = query ?? (view.query as { data?: T; isError: boolean; error: unknown });
  let body: ReactNode;
  if (!source.data) {
    body = source.isError ? <ErrorMessage error={source.error} /> : <Spinner label={`Loading ${title.toLowerCase()}`} />;
  } else {
    body = children(source.data);
  }
  return (
    <section className="space-y-4">
      <PageTitle>{title}</PageTitle>
      <StatsTabs current={current} search={carriedSearch(sp)} />
      <StatsFilters
        values={f}
        years={years}
        games={games}
        groups={groups}
        onChange={setParam}
        onClear={clear}
        filtered={filtered}
      />
      {body}
    </section>
  );
}
