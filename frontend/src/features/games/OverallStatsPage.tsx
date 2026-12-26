import { DataTable, type Column } from "./DataTable";
import { RateText } from "./SampleMarker";
import type { OverallRow } from "./statsApi";
import { useOverallStats } from "./statsApi";
import { Section } from "./statsParts";
import { NoPlays, StatsFrame } from "./StatsFrame";
import { useStatsView } from "./useStatsView";
import { hint } from "./ui";

/** The average finishing position out of 8, two decimals; a dash when the player has no play with an order. */
const position = (n: number | null) => (n === null ? "–" : n.toFixed(2));

/** The favourite game with its plays; a dash when the player has none. */
const favourite = (p: OverallRow) =>
  p.favourite_game === null
    ? "–"
    : `${p.favourite_game.name} (${p.favourite_game.plays} ${p.favourite_game.plays === 1 ? "play" : "plays"})`;

/**
 * `/games/stats/overall`: every player in the filtered plays with their wins, losses, draws, average
 * finishing position and favourite game. The rows come in the server order (plays, then name); a
 * column header sorts them.
 */
export function OverallStatsPage() {
  const view = useStatsView();
  const { filtered, clear, f } = view;
  const query = useOverallStats({ year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind });

  const columns: Column<OverallRow>[] = [
    {
      id: "name",
      header: "Player",
      primary: true,
      sort: (p) => p.name.toLowerCase(),
      render: (p) => (
        <>
          {p.name}
          {p.is_me && <span className="font-normal text-slate-500"> (you)</span>}
          {p.archived && <span className="font-normal text-slate-500"> (archived)</span>}
        </>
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
      id: "position",
      header: "Average position (of 8)",
      numeric: true,
      sort: (p) => p.average_position_8,
      render: (p) => position(p.average_position_8),
    },
    {
      id: "favourite",
      header: "Favourite game",
      sort: (p) => p.favourite_game?.name.toLowerCase() ?? null,
      render: favourite,
    },
  ];

  return (
    <StatsFrame title="Overall" current="overall" view={view} query={query}>
      {(stats) =>
        stats.players.length === 0 ? (
          <NoPlays filtered={filtered} onClear={clear} />
        ) : (
          <Section id="overall-h" title="Players">
            <p className={hint}>
              The average position assumes 8 players and is scaled for games with fewer players (1.00 is first, 8.00
              last). Select a column header to sort.
            </p>
            <DataTable
              label="Overall stats per player"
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
