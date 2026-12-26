import type { ReactNode } from "react";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { PageTitle } from "@/components/PageTitle";
import { Spinner } from "@/components/Spinner";
import { ColumnChart, HBarChart } from "@/features/stats/charts";
import { periodLabel } from "@/features/stats/format";
import { useModulePath } from "@/modules/useCurrentModule";
import { useGames, useGroups } from "./api";
import { Tip } from "./DataTable";
import { HeadToHeadTable } from "./HeadToHead";
import { RivalryMatrix } from "./RivalryMatrix";
import { GameRatings } from "./RatingParts";
import { GamesTable, GroupsTable } from "./StatsTables";
import { useGameStats, type GameStatsOut } from "./statsApi";
import { formatHours } from "./statsFormat";
import { LOW_SAMPLE_MIN_DECIDED } from "./sampleSize";
import { RateText } from "./SampleMarker";
import { Section, StatsFilters, Tile } from "./statsParts";
import { carriedSearch, idParam, isFiltered, readFilters, withFilter, withoutFilters } from "./statsQuery";
import { hint, primary, secondary } from "./ui";

function Overview({ stats, onPickGame }: { stats: GameStatsOut; onPickGame: (id: number) => void }) {
  const t = stats.totals;
  const top = stats.by_game[0];
  return (
    <dl aria-label="Overview" className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
      <Tile label="Plays">{t.plays}</Tile>
      <Tile
        label="Hours played"
        sub={t.plays_with_duration < t.plays ? `${t.plays_with_duration} of ${t.plays} plays timed` : undefined}
      >
        {formatHours(t.hours_played)}
      </Tile>
      {stats.has_me && (
        <>
          <Tile
            label="My record (W-L-D)"
            sub={
              t.my_win_rate === null ? (
                "No decided plays"
              ) : (
                <RateText
                  rate={t.my_win_rate}
                  decided={t.my_wins + t.my_losses + t.my_draws}
                  label=" win rate"
                />
              )
            }
          >
            {t.my_wins}-{t.my_losses}-{t.my_draws}
          </Tile>
          <Tile label="Cooperative">
            {t.cooperative_plays === 0 ? "–" : `${t.cooperative_won} won - ${t.cooperative_lost} lost`}
          </Tile>
        </>
      )}
      <Tile label="Most played game" sub={top ? `${top.plays} ${top.plays === 1 ? "play" : "plays"}` : undefined}>
        {top ? (
          <button
            type="button"
            onClick={() => onPickGame(top.game_id)}
            aria-label={`Show stats for ${top.name} only`}
            className="text-left text-lg font-semibold text-brand-700 hover:underline dark:text-brand-500"
          >
            {top.name}
          </button>
        ) : (
          "–"
        )}
      </Tile>
      {stats.has_me && (
        <Tile
          label={
            <>
              Undecided plays{" "}
              <Tip label="What are undecided plays?">
                Plays without a winner, for example an unfinished game. They count as played but are
                neither a win, a loss nor a draw, so they stay out of every win rate.
              </Tip>
            </>
          }
        >
          {t.my_undecided}
        </Tile>
      )}
    </dl>
  );
}

function Empty({ filtered, onClear, mp }: { filtered: boolean; onClear: () => void; mp: (p: string) => string }) {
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
 * `/games/stats`. The old `?player=` filter (an opponent) moved to the player stats page, so such
 * a link is redirected there with the other filters kept.
 */
export function GamesStatsRoute() {
  const mp = useModulePath();
  const [sp] = useSearchParams();
  const player = idParam(sp.get("player"));
  if (player !== undefined) {
    return <Navigate replace to={`${mp(`/players/${player}/stats`)}${carriedSearch(sp)}`} />;
  }
  return <GamesStatsPage />;
}

/** Game-level win/loss statistics for the application user; the filters live in the URL. */
export function GamesStatsPage() {
  const mp = useModulePath();
  const [sp, setSp] = useSearchParams();
  const f = readFilters(sp);
  const filtered = isFiltered(f);
  const query = useGameStats({ year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind });
  // The game picker lists the games of the chosen kind only.
  const gameOptions = useGames({ limit: 200, sort: "name", archived: "include", kind: f.kind });
  // Archived groups are hidden from the picker unless the URL selects one (their history stays).
  const groupOptions = useGroups("include");

  const setParam = (key: Parameters<typeof withFilter>[1], value: string) => setSp(withFilter(sp, key, value));
  const clear = () => setSp(withoutFilters(sp));
  // Links to a player's stats keep the filters of this page.
  const playerHref = (id: number) => `${mp(`/players/${id}/stats`)}${carriedSearch(sp)}`;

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

  let body: ReactNode;
  if (!stats) {
    body = query.isError ? <ErrorMessage error={query.error} /> : <Spinner label="Loading stats" />;
  } else if (stats.totals.plays === 0) {
    body = <Empty filtered={filtered} onClear={clear} mp={mp} />;
  } else {
    const a = stats.activity;
    body = (
      <>
        {!stats.has_me && (
          <p className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
            Your own player does not exist yet, so there are no head-to-head figures. Log your first play to
            start.{" "}
            <Link to={mp("/plays/new")} className="font-medium underline">
              Log a play
            </Link>
          </p>
        )}
        <Overview stats={stats} onPickGame={(id) => setParam("game", String(id))} />
        <p className={hint}>
          Win rates on fewer than {LOW_SAMPLE_MIN_DECIDED} decided plays are muted and marked "few plays". The
          figure is the same; it just is not reliable yet.
        </p>
        {stats.has_me && (
          <Section id="h2h-h" title="Head to head">
            <p className={hint}>
              Each opponent links to their own stats page, with the filters of this page kept.
            </p>
            {stats.head_to_head.length === 0 ? (
              <p className="text-slate-600 dark:text-slate-400">
                {filtered ? "No plays together with other players match these filters." : "You have not played with anyone else yet."}
              </p>
            ) : (
              <HeadToHeadTable rows={stats.head_to_head} playerHref={playerHref} />
            )}
          </Section>
        )}
        <Section id="rivalries-h" title="Who beats whom">
          <RivalryMatrix filter={{ year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind }} />
        </Section>
        {f.groupId === undefined && stats.groups.length > 0 && (
          <Section id="groups-h" title="Groups">
            <p className={hint}>Each play group with the other filters applied. Select one to see only its plays.</p>
            <GroupsTable rows={stats.groups} onPick={(id) => setParam("group", String(id))} />
          </Section>
        )}
        <Section id="ratings-h" title="Ratings">
          <GameRatings filters={{ year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind }} />
        </Section>
        <Section id="games-h" title="By game">
          <p className={hint}>Select a game to filter every figure on this page to it.</p>
          <GamesTable rows={stats.by_game} onPick={(id) => setParam("game", String(id))} />
        </Section>
        <Section id="activity-h" title="Activity">
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="lg:col-span-2">
              <ColumnChart
                title={a.granularity === "month" ? `Plays per month in ${stats.filters.year}` : "Plays per year"}
                unit="plays"
                data={a.periods.map((p) => ({ label: periodLabel(p.period), value: p.plays }))}
                shortLabel={(l) => (a.granularity === "month" ? l.slice(0, 3) : l)}
              />
            </div>
            <HBarChart
              title="Most played games"
              unit="plays"
              data={a.most_played_games.map((g) => ({ label: g.name, value: g.plays }))}
            />
            <HBarChart
              title="Frequent opponents"
              unit="plays together"
              data={a.frequent_opponents.map((o) => ({ label: o.name, value: o.plays }))}
            />
          </div>
        </Section>
      </>
    );
  }

  return (
    <section className="space-y-4">
      <PageTitle>Game stats</PageTitle>
      <p className="text-sm">
        <Link to={`${mp("/results")}${carriedSearch(sp)}`} className="font-medium text-brand-700 underline dark:text-brand-500">
          Win-loss summary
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
