import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { ColumnChart } from "@/features/stats/charts";
import { DataTable, Tip, type Column } from "./DataTable";
import { isLowPlacementSample, LOW_PLACEMENT_MIN_PLAYS } from "./sampleSize";
import { usePlayerPlacements, type PlacementOut, type StatsFilter } from "./statsApi";
import { num, pct } from "./statsFormat";
import { Tile } from "./statsParts";
import { card, hint } from "./ui";

type Bin = PlacementOut["histogram"][number];
type Bucket = PlacementOut["by_player_count"][number];
type GamePlacement = PlacementOut["by_game"][number];

/** `0.3` -> "0.3"; the bins are tenths or fifths, so one decimal reads them exactly. */
const edge = (x: number) => x.toFixed(1);
const binLabel = (b: Bin) => `${edge(b.low)}–${edge(b.high)}`;

/** The skipped plays as words, only the non-zero reasons: "1 with no order, 2 solo". */
function skippedText(s: PlacementOut["skipped"]): string | undefined {
  const parts = [
    s.no_order > 0 && `${s.no_order} with no order`,
    s.cooperative > 0 && `${s.cooperative} cooperative`,
    s.solo > 0 && `${s.solo} solo`,
  ].filter((x): x is string => typeof x === "string");
  return parts.length ? parts.join(", ") : undefined;
}

/** The "few plays" marker on a placement average, with its explanation. The figure is unchanged. */
function FewPlays({ plays }: { plays: number }) {
  if (!isLowPlacementSample(plays)) return null;
  return (
    <span className="ml-1.5 inline-flex items-center gap-1 align-middle">
      <span className="rounded border border-dashed border-slate-400 px-1.5 text-xs font-medium text-slate-700 dark:border-slate-500 dark:text-slate-300">
        few plays
      </span>
      <Tip label="Why is this marked few plays?">
        Based on {plays} used {plays === 1 ? "play" : "plays"}, fewer than {LOW_PLACEMENT_MIN_PLAYS}. One play can
        move this average a lot. The figure itself is unchanged.
      </Tip>
    </span>
  );
}

/** A 0 to 1 scale with the average as a tick. Decorative: the figure is in the tile next to it. */
function AverageScale({ value }: { value: number }) {
  return (
    <div aria-hidden="true" className="mx-1 mt-3 text-xs text-slate-500 dark:text-slate-400">
      <div className="relative h-4">
        <div className="absolute inset-x-0 top-1.5 h-px bg-slate-300 dark:bg-slate-700" />
        <div
          className="absolute top-0 h-4 w-0.5 -translate-x-1/2 bg-slate-900 dark:bg-slate-100"
          style={{ left: `${value * 100}%` }}
        />
      </div>
      <div className="mt-0.5 flex justify-between">
        <span>first</span>
        <span>last</span>
      </div>
    </div>
  );
}

/** Five (or ten) bins as small bars; the values are in the accessible summary, not only the drawing. */
function MiniBars({ label, bins }: { label: string; bins: Bin[] }) {
  const max = Math.max(1, ...bins.map((b) => b.plays));
  const summary = bins.map((b) => `${binLabel(b)}: ${b.plays}`).join(", ");
  return (
    <div role="img" aria-label={`Placement histogram for ${label}, bins ${summary}`} className="mt-3">
      <div aria-hidden="true" className="flex h-14 items-end gap-1">
        {bins.map((b) => (
          <div key={b.low} className="flex h-full flex-1 flex-col justify-end">
            <div
              className="rounded-sm bg-[#0072B2] dark:bg-[#56B4E9]"
              style={{ height: b.plays === 0 ? 0 : `max(2px, ${(b.plays / max) * 100}%)` }}
            />
          </div>
        ))}
      </div>
      <div aria-hidden="true" className="mt-1 flex justify-between text-xs text-slate-500 dark:text-slate-400">
        <span>0</span>
        <span>1</span>
      </div>
    </div>
  );
}

const countLabel = (b: Bucket) => (b.max_players === null ? `${b.min_players}+ players` : `${b.min_players} players`);

function PlayerCountCard({ bucket }: { bucket: Bucket }) {
  const label = countLabel(bucket);
  return (
    <li className={card}>
      <h3 className="font-medium">{label}</h3>
      <dl className="mt-1 grid grid-cols-3 gap-2 text-sm">
        <div>
          <dt className="text-slate-600 dark:text-slate-400">Plays</dt>
          <dd className="tabular-nums">{bucket.plays}</dd>
        </div>
        <div>
          <dt className="text-slate-600 dark:text-slate-400">Average</dt>
          <dd className="tabular-nums">
            {num(bucket.average_normalised, 2)}
            <FewPlays plays={bucket.plays} />
          </dd>
        </div>
        <div>
          <dt className="text-slate-600 dark:text-slate-400">Win rate</dt>
          <dd className="tabular-nums">{pct(bucket.win_rate)}</dd>
        </div>
      </dl>
      {bucket.plays === 0 ? (
        <p className="mt-3 text-sm text-slate-600 dark:text-slate-400">
          No used plays with {bucket.max_players === null ? `${bucket.min_players} or more` : bucket.min_players} players.
        </p>
      ) : (
        <MiniBars label={label} bins={bucket.histogram} />
      )}
    </li>
  );
}

function PlacementBody({ p, onPick }: { p: PlacementOut; onPick: (gameId: number) => void }) {
  const skipped = skippedText(p.skipped);

  if (p.plays === 0) {
    return (
      <div className="rounded-lg border border-dashed border-slate-300 p-6 dark:border-slate-700">
        <p className="text-slate-700 dark:text-slate-300">No plays with a placement yet.</p>
        <p className={hint}>
          A play has a placement when it is not cooperative or solo, and every player has a rank or every player
          has a score, so there is an order.
          {skipped && ` Plays here not counted: ${skipped}.`}
        </p>
      </div>
    );
  }

  const columns: Column<GamePlacement>[] = [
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
        </button>
      ),
    },
    { id: "plays", header: "Plays", numeric: true, sort: (g) => g.plays, render: (g) => g.plays },
    {
      id: "avg",
      header: "Average placement",
      numeric: true,
      sort: (g) => g.average_normalised,
      render: (g) => (
        <>
          {num(g.average_normalised, 2)}
          <FewPlays plays={g.plays} />
        </>
      ),
    },
    { id: "rate", header: "Win rate", numeric: true, sort: (g) => g.win_rate, render: (g) => pct(g.win_rate) },
  ];

  return (
    <>
      <p className={hint}>
        Each play is placed from 0 (first) to 1 (last), normalised for the number of players, so a 2-player and a
        5-player play can be compared. Tied players share their positions.
      </p>
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        <Tile label="Plays with a placement" sub={skipped && `Not counted: ${skipped}`}>
          {p.plays}
        </Tile>
        <Tile label="Average placement" sub="0 = first, 1 = last">
          {num(p.average_normalised, 2)}
          <FewPlays plays={p.plays} />
        </Tile>
        <Tile label="Average position" sub={`Of ${num(p.players_average_raw)} players on average`}>
          {num(p.average_raw, 2)}
        </Tile>
      </dl>
      {p.average_normalised !== null && <AverageScale value={p.average_normalised} />}
      <ColumnChart
        title="Normalised placement (0 = first, 1 = last)"
        unit="plays"
        data={p.histogram.map((b) => ({ label: binLabel(b), value: b.plays }))}
        shortLabel={(l) => l.split("–")[0] ?? l}
      />
      <div className="space-y-2">
        <h3 className="text-base font-semibold">By player count</h3>
        <ul aria-label="Placement by player count" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {p.by_player_count.map((b) => (
            <PlayerCountCard key={b.min_players} bucket={b} />
          ))}
        </ul>
      </div>
      <div className="space-y-2">
        <h3 className="text-base font-semibold">Placement by game</h3>
        <DataTable
          label="Placement per game"
          columns={columns}
          rows={p.by_game}
          rowKey={(g) => g.game_id}
          defaultSort={{ id: "plays", dir: "desc" }}
        />
      </div>
    </>
  );
}

/**
 * The placement figures of one player (the player page's "Where they place" section): a summary, the
 * histogram of normalised placement, the count view and the per-game table. Filters are the page's.
 */
export function PlayerPlacement({
  playerId,
  filters,
  onPick,
}: {
  playerId: number;
  filters: StatsFilter;
  onPick: (gameId: number) => void;
}) {
  const query = usePlayerPlacements({ ...filters, playerId });
  if (!query.data) {
    return query.isError ? <ErrorMessage error={query.error} /> : <Spinner label="Loading placements" />;
  }
  return <PlacementBody p={query.data} onPick={onPick} />;
}
