import { Link } from "react-router-dom";
import { DataTable, Tip, type Column } from "./DataTable";
import { formatDate } from "./format";
import type { H2H, H2HGame } from "./statsApi";
import { pct, streakLabel, streakWords } from "./statsFormat";
import { isLowSample } from "./sampleSize";
import { RateText } from "./SampleMarker";
import { hint } from "./ui";

const ME_BAR = "bg-[#0072B2] dark:bg-[#56B4E9]";
const THEM_BAR = "bg-[#E69F00] dark:bg-[#E69F00]";

/**
 * Two bars on one track: my win rate grows from the left, theirs from the right; the grey gap is
 * draws, plays neither of us won and undecided plays. The numbers are also text, so colour never
 * carries the information.
 */
export function RateBar({ mine, theirs, name }: { mine: number | null; theirs: number | null; name: string }) {
  const text =
    mine === null && theirs === null
      ? "No decided plays"
      : `You ${pct(mine)}, ${name} ${pct(theirs)}`;
  return (
    <span className="inline-flex w-full min-w-24 items-center">
      <span
        role="img"
        aria-label={text}
        title={text}
        className="relative block h-3 w-full overflow-hidden rounded-sm bg-slate-200 dark:bg-slate-700"
      >
        <span
          className={`absolute inset-y-0 left-0 ${ME_BAR}`}
          style={{ width: `${(mine ?? 0) * 100}%` }}
        />
        <span
          className={`absolute inset-y-0 right-0 ${THEM_BAR}`}
          style={{ width: `${(theirs ?? 0) * 100}%` }}
        />
      </span>
    </span>
  );
}

function Record({ h }: { h: H2H }) {
  return (
    <span>
      <span aria-hidden="true">
        {h.my_wins} - {h.their_wins} - {h.draws}
      </span>
      <span className="sr-only">
        You won {h.my_wins}, {h.name} won {h.their_wins}, {h.draws} {h.draws === 1 ? "draw" : "draws"}.
      </span>{" "}
      <Tip label={`Plays neither of you won against ${h.name}`}>
        Neither: {h.neither} {h.neither === 1 ? "play" : "plays"} against {h.name} that someone else won.
        {h.undecided > 0 && ` ${h.undecided} had no winner at all.`}
      </Tip>
    </span>
  );
}

function coop(won: number, lost: number): string {
  return won + lost === 0 ? "–" : `${won} won - ${lost} lost`;
}

function GameBreakdown({ h }: { h: H2H }) {
  return (
    <div>
      <p className="mb-1 text-sm font-medium">Games with {h.name}</p>
      <div className="overflow-x-auto">
        <table aria-label={`Games with ${h.name}`} className="w-full text-sm tabular-nums">
          <thead className="text-left text-slate-600 dark:text-slate-400">
            <tr>
              <th scope="col" className="py-1 pr-3 font-medium">
                Game
              </th>
              <th scope="col" className="py-1 pr-3 text-right font-medium">
                Plays
              </th>
              <th scope="col" className="py-1 pr-3 text-right font-medium">
                My wins
              </th>
              <th scope="col" className="py-1 pr-3 text-right font-medium">
                Their wins
              </th>
              <th scope="col" className="py-1 text-right font-medium">
                Draws
              </th>
            </tr>
          </thead>
          <tbody>
            {h.games.map((g: H2HGame) => (
              <tr key={g.game_id} className="border-t border-slate-200 dark:border-slate-800">
                <th scope="row" className="py-1 pr-3 text-left font-normal">
                  {g.name}
                  {g.cooperative_won + g.cooperative_lost > 0 && (
                    <span className="block text-xs text-slate-600 dark:text-slate-400">
                      co-op: {coop(g.cooperative_won, g.cooperative_lost)}
                    </span>
                  )}
                </th>
                <td className="py-1 pr-3 text-right">{g.plays_together}</td>
                <td className="py-1 pr-3 text-right">{g.my_wins}</td>
                <td className="py-1 pr-3 text-right">{g.their_wins}</td>
                <td className="py-1 text-right">{g.draws}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** The opponent's own stats page; the table on that page has no link (it is about that player). */
const playerStatsColumn = (playerHref: (id: number) => string): Column<H2H> => ({
  id: "player",
  header: "Player stats",
  render: (h) => (
    <Link
      to={playerHref(h.player_id)}
      className="text-brand-700 underline-offset-2 hover:underline dark:text-brand-500"
    >
      {`${h.name}'s stats`}
    </Link>
  ),
});

const columns: Column<H2H>[] = [
  {
    id: "name",
    header: "Opponent",
    primary: true,
    render: (h) => (
      <>
        {h.name}
        {h.archived && <span className="font-normal text-slate-500"> (archived)</span>}
      </>
    ),
  },
  { id: "plays", header: "Plays together", numeric: true, sort: (h) => h.plays_together, render: (h) => h.plays_together },
  { id: "record", header: "Me - them - draws", render: (h) => <Record h={h} /> },
  {
    id: "mine",
    header: "My win rate",
    numeric: true,
    sort: (h) => h.my_win_rate,
    render: (h) => <RateText rate={h.my_win_rate} decided={h.decided_plays} />,
  },
  {
    id: "theirs",
    header: "Their win rate",
    numeric: true,
    sort: (h) => h.their_win_rate,
    render: (h) => <RateText rate={h.their_win_rate} decided={h.decided_plays} />,
  },
  {
    id: "bar",
    header: "Win rates",
    render: (h) => (
      <span className={isLowSample(h.decided_plays) ? "opacity-60" : undefined}>
        <RateBar mine={h.my_win_rate} theirs={h.their_win_rate} name={h.name} />
      </span>
    ),
  },
  {
    id: "streak",
    header: "Streak",
    render: (h) => (
      <span>
        <span className="font-semibold">{streakLabel(h.current_streak)}</span>{" "}
        <span className="text-slate-600 dark:text-slate-400">{streakWords(h.current_streak, h.name)}</span>
        <span className="block text-xs text-slate-600 dark:text-slate-400">
          Best: you {h.best_streak_me}, {h.name} {h.best_streak_them}
        </span>
      </span>
    ),
  },
  { id: "coop", header: "Co-op together", render: (h) => coop(h.cooperative_won, h.cooperative_lost) },
  {
    id: "last",
    header: "Last played",
    sort: (h) => h.last_played_at,
    render: (h) => (h.last_played_at ? formatDate(h.last_played_at) : "–"),
  },
];

export function HeadToHeadTable({ rows, playerHref }: { rows: H2H[]; playerHref?: (id: number) => string }) {
  const cols = playerHref ? [...columns, playerStatsColumn(playerHref)] : columns;
  return (
    <div className="space-y-2">
      <p className={hint}>
        Competitive plays only; the co-op record is kept apart. Win rate is the share of decided plays
        together. The bar shows your rate from the left (blue) and theirs from the right (orange); the
        grey gap is draws and plays neither of you won.
      </p>
      <DataTable
        label="Head to head"
        columns={cols}
        rows={rows}
        rowKey={(h) => h.player_id}
        rowName={(h) => h.name}
        defaultSort={{ id: "plays", dir: "desc" }}
        detail={(h) => <GameBreakdown h={h} />}
      />
    </div>
  );
}
