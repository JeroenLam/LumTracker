import { DataTable, type Column } from "./DataTable";
import { formatDate } from "./format";
import type { GameRow, GroupRow, PlayerGameRow } from "./statsApi";
import { num } from "./statsFormat";
import { RateText } from "./SampleMarker";

const date = (iso: string | null) => (iso ? formatDate(iso) : "–");
const coop = (won: number, lost: number) => (won + lost === 0 ? "–" : `${won} won - ${lost} lost`);

export function GamesTable({ rows, onPick }: { rows: GameRow[]; onPick: (id: number) => void }) {
  const columns: Column<GameRow>[] = [
    {
      id: "name",
      header: "Game",
      primary: true,
      sort: (g) => g.name.toLowerCase(),
      render: (g) => (
        <button
          type="button"
          onClick={() => onPick(g.game_id)}
          aria-label={`Show stats for ${g.name} only`}
          className="text-left text-brand-700 underline-offset-2 hover:underline dark:text-brand-500"
        >
          {g.name}
          {g.archived && <span className="font-normal text-slate-500"> (archived)</span>}
        </button>
      ),
    },
    { id: "plays", header: "Plays", numeric: true, sort: (g) => g.plays, render: (g) => g.plays },
    { id: "my", header: "My plays", numeric: true, sort: (g) => g.my_plays, render: (g) => g.my_plays },
    { id: "wins", header: "Wins", numeric: true, sort: (g) => g.my_wins, render: (g) => g.my_wins },
    { id: "losses", header: "Losses", numeric: true, sort: (g) => g.my_losses, render: (g) => g.my_losses },
    { id: "draws", header: "Draws", numeric: true, sort: (g) => g.my_draws, render: (g) => g.my_draws },
    {
      id: "rate",
      header: "Win rate",
      numeric: true,
      sort: (g) => g.my_win_rate,
      render: (g) => <RateText rate={g.my_win_rate} decided={g.my_wins + g.my_losses + g.my_draws} />,
    },
    {
      id: "score",
      header: "Avg score (mine / all)",
      numeric: true,
      sort: (g) => g.my_average_score,
      render: (g) =>
        g.average_score === null && g.my_average_score === null
          ? "–"
          : `${num(g.my_average_score)} / ${num(g.average_score)}`,
    },
    { id: "coop", header: "Co-op", render: (g) => coop(g.cooperative_won, g.cooperative_lost) },
    { id: "last", header: "Last played", sort: (g) => g.last_played_at, render: (g) => date(g.last_played_at) },
    {
      id: "opp",
      header: "Top opponents",
      render: (g) =>
        g.opponents.length === 0
          ? "–"
          : g.opponents.map((o) => `${o.name} (${o.wins} ${o.wins === 1 ? "win" : "wins"})`).join(", "),
    },
  ];
  return (
    <DataTable
      label="Stats per game"
      columns={columns}
      rows={rows}
      rowKey={(g) => g.game_id}
      defaultSort={{ id: "plays", dir: "desc" }}
    />
  );
}

export function GroupsTable({ rows, onPick }: { rows: GroupRow[]; onPick: (id: number) => void }) {
  const columns: Column<GroupRow>[] = [
    {
      id: "name",
      header: "Group",
      primary: true,
      sort: (g) => g.name.toLowerCase(),
      render: (g) => (
        <button
          type="button"
          onClick={() => onPick(g.group_id)}
          aria-label={`Show stats for the group ${g.name} only`}
          className="text-left text-brand-700 underline-offset-2 hover:underline dark:text-brand-500"
        >
          {g.name}
          {g.archived && <span className="font-normal text-slate-500"> (archived)</span>}
        </button>
      ),
    },
    { id: "plays", header: "Plays", numeric: true, sort: (g) => g.plays, render: (g) => g.plays },
    { id: "wins", header: "Wins", numeric: true, sort: (g) => g.my_wins, render: (g) => g.my_wins },
    { id: "losses", header: "Losses", numeric: true, sort: (g) => g.my_losses, render: (g) => g.my_losses },
    { id: "draws", header: "Draws", numeric: true, sort: (g) => g.my_draws, render: (g) => g.my_draws },
    {
      id: "rate",
      header: "Win rate",
      numeric: true,
      sort: (g) => g.my_win_rate,
      render: (g) => <RateText rate={g.my_win_rate} decided={g.my_wins + g.my_losses + g.my_draws} />,
    },
  ];
  return (
    <DataTable
      label="Stats per group"
      columns={columns}
      rows={rows}
      rowKey={(g) => g.group_id}
      defaultSort={{ id: "plays", dir: "desc" }}
    />
  );
}

/** One player's record per game: the plays with them, their wins and win rate, and the record versus me. */
export function PlayerGamesTable({
  rows,
  onPick,
}: {
  rows: PlayerGameRow[];
  onPick: (id: number) => void;
}) {
  const columns: Column<PlayerGameRow>[] = [
    {
      id: "name",
      header: "Game",
      primary: true,
      sort: (g) => g.name.toLowerCase(),
      render: (g) => (
        <button
          type="button"
          onClick={() => onPick(g.game_id)}
          aria-label={`Show stats for ${g.name} only`}
          className="text-left text-brand-700 underline-offset-2 hover:underline dark:text-brand-500"
        >
          {g.name}
          {g.archived && <span className="font-normal text-slate-500"> (archived)</span>}
        </button>
      ),
    },
    { id: "plays", header: "Plays", numeric: true, sort: (g) => g.plays, render: (g) => g.plays },
    { id: "wins", header: "Wins", numeric: true, sort: (g) => g.wins, render: (g) => (g.wins === null ? "–" : g.wins) },
    {
      id: "rate",
      header: "Win rate",
      numeric: true,
      sort: (g) => g.win_rate,
      // `decided` is null for other players: the API gives their wins per game, not their decided plays.
      render: (g) => <RateText rate={g.win_rate} decided={g.decided} />,
    },
    { id: "mine", header: "My wins", numeric: true, sort: (g) => g.my_wins, render: (g) => g.my_wins },
    { id: "draws", header: "Draws", numeric: true, sort: (g) => g.my_draws, render: (g) => g.my_draws },
    { id: "last", header: "Last played", sort: (g) => g.last_played_at, render: (g) => date(g.last_played_at) },
  ];
  return (
    <DataTable
      label="Stats per game"
      columns={columns}
      rows={rows}
      rowKey={(g) => g.game_id}
      defaultSort={{ id: "plays", dir: "desc" }}
    />
  );
}
