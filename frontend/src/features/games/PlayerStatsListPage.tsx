import { Link } from "react-router-dom";
import { useModulePath } from "@/modules/useCurrentModule";
import { DataTable, type Column } from "./DataTable";
import { RateText } from "./SampleMarker";
import type { PlayerRow } from "./statsApi";
import { num } from "./statsFormat";
import { Section } from "./statsParts";
import { NoPlays, StatsFrame } from "./StatsFrame";
import { carriedSearch } from "./statsQuery";
import { useStatsView } from "./useStatsView";
import { hint } from "./ui";

const coop = (won: number, lost: number) => (won + lost === 0 ? "–" : `${won} won - ${lost} lost`);

/** `/games/stats/players`: every player in the filtered plays with their figures; a name opens their page. */
export function PlayerStatsListPage() {
  const mp = useModulePath();
  const view = useStatsView();
  const { sp, filtered, clear } = view;
  const href = (id: number) => `${mp(`/players/${id}/stats`)}${carriedSearch(sp)}`;

  const columns: Column<PlayerRow>[] = [
    {
      id: "name",
      header: "Player",
      primary: true,
      sort: (p) => p.name.toLowerCase(),
      render: (p) => (
        <Link to={href(p.player_id)} className="text-brand-700 underline-offset-2 hover:underline dark:text-brand-500">
          {p.name}
          {p.is_me && <span className="font-normal text-slate-500"> (you)</span>}
          {p.archived && <span className="font-normal text-slate-500"> (archived)</span>}
        </Link>
      ),
    },
    { id: "plays", header: "Plays", numeric: true, sort: (p) => p.plays, render: (p) => p.plays },
    { id: "wins", header: "Wins", numeric: true, sort: (p) => p.wins, render: (p) => p.wins },
    { id: "losses", header: "Losses", numeric: true, sort: (p) => p.losses, render: (p) => p.losses },
    { id: "draws", header: "Draws", numeric: true, sort: (p) => p.draws, render: (p) => p.draws },
    {
      id: "rate",
      header: "Win rate",
      numeric: true,
      sort: (p) => p.win_rate,
      render: (p) => <RateText rate={p.win_rate} decided={p.wins + p.losses + p.draws} />,
    },
    {
      id: "rank",
      header: "Average rank",
      numeric: true,
      sort: (p) => p.average_rank,
      render: (p) => num(p.average_rank),
    },
    {
      id: "score",
      header: "Average score",
      numeric: true,
      sort: (p) => p.average_score,
      render: (p) => num(p.average_score),
    },
    { id: "coop", header: "Co-op", render: (p) => coop(p.cooperative_won, p.cooperative_lost) },
  ];

  return (
    <StatsFrame title="Player stats" current="players" view={view}>
      {(stats) =>
        stats.totals.plays === 0 ? (
          <NoPlays filtered={filtered} onClear={clear} />
        ) : (
          <Section id="players-h" title="Players">
            <p className={hint}>Select a name to open that player&apos;s stats, with the filters of this page kept.</p>
            <DataTable
              label="Stats per player"
              columns={columns}
              rows={stats.players}
              rowKey={(p) => p.player_id}
              defaultSort={{ id: "plays", dir: "desc" }}
            />
          </Section>
        )
      }
    </StatsFrame>
  );
}
