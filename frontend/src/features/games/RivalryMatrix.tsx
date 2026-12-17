import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { LowSample } from "./SampleMarker";
import {
  useRivalries,
  type RivalriesOut,
  type RivalryCell,
  type RivalryPair,
  type RivalryPlayer,
  type StatsFilter,
} from "./statsApi";
import { isLowSample } from "./sampleSize";
import { cellTone, describeCell, playerLabel } from "./rivalryFormat";
import { hint } from "./ui";

/** Muted text for a pair with few decided plays (the same as a low-sample win rate). */
const MUTED = "text-slate-500 dark:text-slate-400";
const TEXT = "text-slate-900 dark:text-slate-100";

function cellFor(m: RivalriesOut, a: number, b: number): RivalryCell | undefined {
  return m.cells.find((c) => c.player_id === a && c.opponent_id === b);
}

function MatrixCell({ row, col, cell }: { row: RivalryPlayer; col: RivalryPlayer; cell: RivalryCell }) {
  const low = isLowSample(cell.decided_plays);
  const rowName = playerLabel(row);
  const colName = playerLabel(col);
  const detail = describeCell(rowName, colName, cell);
  return (
    <td
      title={detail}
      className={`${cellTone(cell)} ${low ? MUTED : TEXT} whitespace-nowrap border border-white px-2 py-1.5 text-center dark:border-slate-900`}
    >
      <span aria-hidden="true" className="font-medium">
        {cell.decided_plays === 0 ? "–" : `${cell.wins}-${cell.losses}`}
      </span>
      {cell.ties > 0 && (
        <span aria-hidden="true" className="block text-xs text-slate-600 dark:text-slate-300">
          {cell.ties} {cell.ties === 1 ? "tie" : "ties"}
        </span>
      )}
      <span className="sr-only">{detail}</span>
      <LowSample decided={cell.decided_plays} />
    </td>
  );
}

/** The matrix: rows beat columns. An accessible table; it scrolls sideways on a narrow screen. */
export function RivalryTable({ data }: { data: RivalriesOut }) {
  const { players } = data;
  return (
    <div className="overflow-x-auto">
      <table aria-label="Who beats whom" className="border-separate border-spacing-0 text-sm tabular-nums">
        <caption className="sr-only">
          Each row player against each column player: how many plays the row player placed above the column
          player, and how many the other way round, with ties and undecided plays. Rows beat columns.
        </caption>
        <thead>
          <tr>
            <th scope="col" className="px-2 py-1.5 text-left font-medium">
              <span className="sr-only">Row player</span>
            </th>
            {players.map((p) => (
              <th key={p.player_id} scope="col" className="px-2 py-1.5 text-center font-medium">
                {playerLabel(p)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {players.map((row) => (
            <tr key={row.player_id}>
              <th scope="row" className="whitespace-nowrap px-2 py-1.5 text-left font-medium">
                {playerLabel(row)}
              </th>
              {players.map((col) => {
                if (col.player_id === row.player_id) {
                  return (
                    <td key={col.player_id} className="bg-slate-200 text-center text-slate-500 dark:bg-slate-700 dark:text-slate-400">
                      <span aria-hidden="true">–</span>
                      <span className="sr-only">Same player</span>
                    </td>
                  );
                }
                const cell = cellFor(data, row.player_id, col.player_id);
                if (!cell) return <td key={col.player_id} />;
                return <MatrixCell key={col.player_id} row={row} col={col} cell={cell} />;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The list fallback: the most-played pairs with the closest record first, as text. */
export function ClosestRivalries({ pairs, players }: { pairs: RivalryPair[]; players: RivalryPlayer[] }) {
  const label = (id: number, fallback: string) => {
    const p = players.find((x) => x.player_id === id);
    return p ? playerLabel(p) : fallback;
  };
  return (
    <ul aria-label="Closest rivalries" className="space-y-2 text-sm">
      {pairs.map((p) => {
        const name = label(p.player_id, p.name);
        const other = label(p.opponent_id, p.opponent_name);
        return (
          <li key={`${p.player_id}-${p.opponent_id}`} className="flex flex-wrap items-baseline gap-x-2">
            <span className="font-medium">
              {name} and {other}
            </span>
            <span>
              {p.plays} {p.plays === 1 ? "play" : "plays"} together: {name} placed above {other} {p.wins} times,{" "}
              {other} above {name} {p.losses} times, {p.ties} tied
            </span>
            {isLowSample(p.decided_plays) && <LowSample decided={p.decided_plays} />}
          </li>
        );
      })}
    </ul>
  );
}

/** The who-beats-whom section of the game stats page; loads its own data, so an error stays local. */
export function RivalryMatrix({ filter }: { filter: StatsFilter }) {
  const query = useRivalries(filter);
  if (query.isError) return <ErrorMessage error={query.error} />;
  if (!query.data) return <Spinner label="Loading who beats whom" />;
  const data = query.data;
  if (data.players.length < 2) {
    return <p className="text-slate-600 dark:text-slate-400">Two or more players are needed for a rivalry.</p>;
  }
  return (
    <div className="space-y-4">
      <p className={hint}>
        Rows beat columns. Each cell is how often the row player placed above the column player in the plays they
        both took part in (by rank, else by score); ties and undecided plays are written in the cell. Cooperative
        and solo plays are left out. Pairs with fewer than 5 decided plays are muted and marked "few plays".
      </p>
      <RivalryTable data={data} />
      <div>
        <h3 className="mb-1 text-sm font-medium">Closest rivalries</h3>
        <p className={hint}>The pairs that played most, the closest record first.</p>
        {data.top_rivalries.length === 0 ? (
          <p className="text-slate-600 dark:text-slate-400">No pair has played together yet.</p>
        ) : (
          <ClosestRivalries pairs={data.top_rivalries} players={data.players} />
        )}
      </div>
    </div>
  );
}
