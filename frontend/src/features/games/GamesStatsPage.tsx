import { Link, Navigate, useLocation, useSearchParams } from "react-router-dom";
import { ColumnChart, HBarChart } from "@/features/stats/charts";
import { periodLabel } from "@/features/stats/format";
import { useModulePath } from "@/modules/useCurrentModule";
import { Tip } from "./DataTable";
import { FinishingComparison } from "./FinishingComparison";
import { HeadToHeadTable } from "./HeadToHead";
import { GroupsTable } from "./StatsTables";
import { formatHours } from "./statsFormat";
import type { GameStatsOut, StatsFilter } from "./statsApi";
import { LOW_SAMPLE_MIN_DECIDED } from "./sampleSize";
import { RateText } from "./SampleMarker";
import { Section, Tile } from "./statsParts";
import { StatsFrame, NoPlays } from "./StatsFrame";
import { carriedSearch, idParam } from "./statsQuery";
import { useStatsView } from "./useStatsView";
import { hint } from "./ui";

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
  return <MyStatsPage />;
}

/** `/games/results` was the win-loss summary; it now lives on My stats with the filters kept. */
export function ResultsRedirect() {
  const mp = useModulePath();
  const { search } = useLocation();
  return <Navigate replace to={`${mp("/stats")}${search}`} />;
}

/** My stats: the application user's own figures, the head to head summary, groups and activity. */
export function MyStatsPage() {
  const mp = useModulePath();
  const view = useStatsView();
  const { f, filtered, clear, setParam } = view;
  const playerHref = (id: number) => `${mp(`/players/${id}/stats`)}${carriedSearch(view.sp)}`;
  return (
    <StatsFrame title="My stats" current="mine" view={view}>
      {(stats) =>
        stats.totals.plays === 0 ? (
          <NoPlays filtered={filtered} onClear={clear} />
        ) : (
          <MyStatsBody
            stats={stats}
            filters={{ year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind }}
            filtered={filtered}
            groupFiltered={f.groupId !== undefined}
            playerHref={playerHref}
            onPickGame={(id) => setParam("game", String(id))}
            onPickGroup={(id) => setParam("group", String(id))}
          />
        )
      }
    </StatsFrame>
  );
}

function MyStatsBody({
  stats,
  filters,
  filtered,
  groupFiltered,
  playerHref,
  onPickGame,
  onPickGroup,
}: {
  stats: GameStatsOut;
  filters: StatsFilter;
  filtered: boolean;
  groupFiltered: boolean;
  playerHref: (id: number) => string;
  onPickGame: (id: number) => void;
  onPickGroup: (id: number) => void;
}) {
  const mp = useModulePath();
  const a = stats.activity;
  const me = stats.players.find((p) => p.is_me);
  return (
    <>
      {!stats.has_me && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
          Your own player does not exist yet, so there are no head-to-head figures. Log your first play to start.{" "}
          <Link to={mp("/plays/new")} className="font-medium underline">
            Log a play
          </Link>
        </p>
      )}
      <Overview stats={stats} onPickGame={onPickGame} />
      <p className={hint}>
        Win rates on fewer than {LOW_SAMPLE_MIN_DECIDED} decided plays are muted and marked "few plays". The figure is
        the same; it just is not reliable yet.
      </p>
      {stats.has_me && (
        <Section id="h2h-h" title="Head to head">
          <p className={hint}>Each opponent links to their own stats page, with the filters of this page kept.</p>
          {stats.head_to_head.length === 0 ? (
            <p className="text-slate-600 dark:text-slate-400">
              {filtered ? "No plays together with other players match these filters." : "You have not played with anyone else yet."}
            </p>
          ) : (
            <HeadToHeadTable rows={stats.head_to_head} playerHref={playerHref} />
          )}
        </Section>
      )}
      {me !== undefined && (
        <Section id="finishes-h" title="Finishing against you">
          <FinishingComparison playerId={me.player_id} name="you" filters={filters} />
        </Section>
      )}
      {!groupFiltered && stats.groups.length > 0 && (
        <Section id="groups-h" title="Groups">
          <p className={hint}>Each play group with the other filters applied. Select one to see only its plays.</p>
          <GroupsTable rows={stats.groups} onPick={onPickGroup} />
        </Section>
      )}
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
