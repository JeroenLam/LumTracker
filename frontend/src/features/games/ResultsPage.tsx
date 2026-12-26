import { Link, useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { PageTitle } from "@/components/PageTitle";
import { Spinner } from "@/components/Spinner";
import { useModulePath } from "@/modules/useCurrentModule";
import { useGames, useGroups } from "./api";
import { DataTable, type Column } from "./DataTable";
import { RateText } from "./SampleMarker";
import { type GameStatsOut, type H2H, type GameRow, useGameStats } from "./statsApi";
import { Section, StatsFilters, Tile } from "./statsParts";
import { carriedSearch, isFiltered, readFilters, withFilter, withoutFilters } from "./statsQuery";
import { hint, primary, secondary } from "./ui";

/** Wins, losses and draws of one row, and the decided plays the win rate rests on. */
function decided(wins: number, losses: number, draws: number): number {
  return wins + losses + draws;
}

function Overview({ stats }: { stats: GameStatsOut }) {
  const t = stats.totals;
  const n = decided(t.my_wins, t.my_losses, t.my_draws);
  return (
    <dl aria-label="Results overview" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Tile label="Wins">{t.my_wins}</Tile>
      <Tile label="Losses">{t.my_losses}</Tile>
      <Tile label="Draws">{t.my_draws}</Tile>
      <Tile
        label="Win rate"
        sub={
          t.my_win_rate === null ? (
            "No decided plays"
          ) : (
            <RateText rate={t.my_win_rate} decided={n} label={` of ${n} decided`} />
          )
        }
      >
        {t.my_win_rate === null ? "–" : <RateText rate={t.my_win_rate} decided={n} />}
      </Tile>
    </dl>
  );
}

function gameColumns(): Column<GameRow>[] {
  return [
    {
      id: "name",
      header: "Game",
      primary: true,
      sort: (g) => g.name.toLowerCase(),
      render: (g) => (
        <>
          {g.name}
          {g.archived && <span className="font-normal text-slate-500"> (archived)</span>}
        </>
      ),
    },
    { id: "wins", header: "Wins", numeric: true, sort: (g) => g.my_wins, render: (g) => g.my_wins },
    { id: "losses", header: "Losses", numeric: true, sort: (g) => g.my_losses, render: (g) => g.my_losses },
    { id: "draws", header: "Draws", numeric: true, sort: (g) => g.my_draws, render: (g) => g.my_draws },
    {
      id: "rate",
      header: "Win rate",
      numeric: true,
      sort: (g) => g.my_win_rate,
      render: (g) => (
        <RateText rate={g.my_win_rate} decided={decided(g.my_wins, g.my_losses, g.my_draws)} />
      ),
    },
  ];
}

function opponentColumns(): Column<H2H>[] {
  return [
    {
      id: "name",
      header: "Opponent",
      primary: true,
      sort: (h) => h.name.toLowerCase(),
      render: (h) => h.name,
    },
    { id: "wins", header: "Your wins", numeric: true, sort: (h) => h.my_wins, render: (h) => h.my_wins },
    { id: "losses", header: "Their wins", numeric: true, sort: (h) => h.their_wins, render: (h) => h.their_wins },
    { id: "draws", header: "Draws", numeric: true, sort: (h) => h.draws, render: (h) => h.draws },
    {
      id: "rate",
      header: "Your win rate",
      numeric: true,
      sort: (h) => h.my_win_rate,
      render: (h) => (
        <RateText rate={h.my_win_rate} decided={decided(h.my_wins, h.their_wins, h.draws)} />
      ),
    },
  ];
}

/**
 * `/games/results`: the win, loss and draw counts and win rates of the application user, with the
 * same filters as the game stats page. Nothing else: no activity, rivalries or ratings.
 */
export function ResultsPage() {
  const mp = useModulePath();
  const [sp, setSp] = useSearchParams();
  const f = readFilters(sp);
  const filtered = isFiltered(f);
  const query = useGameStats({ year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind });
  const gameOptions = useGames({ limit: 200, sort: "name", archived: "include", kind: f.kind });
  const groupOptions = useGroups("include");

  const setParam = (key: Parameters<typeof withFilter>[1], value: string) => setSp(withFilter(sp, key, value));
  const clear = () => setSp(withoutFilters(sp));

  const stats = query.data;
  const years = stats
    ? f.year && !stats.activity.available_years.includes(f.year)
      ? [f.year, ...stats.activity.available_years]
      : stats.activity.available_years
    : f.year
      ? [f.year]
      : [];
  const games = gameOptions.data?.items ?? [];
  const groups = (groupOptions.data ?? []).filter((g) => !g.archived || g.id === f.groupId);

  let body;
  if (!stats) {
    body = query.isError ? <ErrorMessage error={query.error} /> : <Spinner label="Loading results" />;
  } else if (stats.totals.plays === 0) {
    body = (
      <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
        <p className="text-slate-700 dark:text-slate-300">
          {filtered ? "No plays match these filters." : "No plays yet. Log a play to see your results."}
        </p>
        <div className="mt-3 flex flex-wrap justify-center gap-2">
          {filtered && (
            <button type="button" className={secondary} onClick={clear}>
              Clear filters
            </button>
          )}
          <Link to={mp("/plays/new")} className={primary}>
            Log a play
          </Link>
        </div>
      </div>
    );
  } else {
    body = (
      <>
        <Overview stats={stats} />
        <p className={hint}>
          Win rates on fewer than 5 decided plays are muted and marked "few plays". Undecided plays (no winner)
          are not counted in any figure here.
        </p>
        <Section id="results-games-h" title="By game">
          <DataTable
            label="Results by game"
            columns={gameColumns()}
            rows={stats.by_game}
            rowKey={(g) => g.game_id}
            rowName={(g) => g.name}
            defaultSort={{ id: "wins", dir: "desc" }}
          />
        </Section>
        {stats.has_me && (
          <Section id="results-opponents-h" title="Against each player">
            <DataTable
              label="Results against each player"
              columns={opponentColumns()}
              rows={stats.head_to_head}
              rowKey={(h) => h.player_id}
              rowName={(h) => h.name}
              defaultSort={{ id: "wins", dir: "desc" }}
            />
          </Section>
        )}
      </>
    );
  }

  return (
    <section className="space-y-4">
      <PageTitle>Results</PageTitle>
      <p className="text-sm">
        <Link to={`${mp("/stats")}${carriedSearch(sp)}`} className="font-medium text-brand-700 underline dark:text-brand-500">
          Full game statistics
        </Link>
      </p>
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
