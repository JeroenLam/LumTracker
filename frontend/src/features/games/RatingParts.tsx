import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { DataTable, Tip, type Column } from "./DataTable";
import { formatChange } from "./statsFormat";
import { isLowRatingSample, LOW_RATING_MIN_PLAYS } from "./sampleSize";
import { useRatings, type RatingRow, type RatingsOut, type StatsFilter } from "./statsApi";
import { Tile } from "./statsParts";
import { card, hint } from "./ui";

/** Muted styling for a rating that rests on few rated plays. Colour is not the only cue: the marker is text. */
const MUTED = "text-slate-500 dark:text-slate-400";

/** The rating starts at this value in every period (see `docs/games-stats.md`, "Rating"). */
const START_RATING = 1500;

/** The "few plays" marker on a rating, with its explanation. The figure is unchanged. */
export function RatingFewPlays({ ratedPlays }: { ratedPlays: number }) {
  if (!isLowRatingSample(ratedPlays)) return null;
  return (
    <span className="ml-1.5 inline-flex items-center gap-1 align-middle">
      <span className="rounded border border-dashed border-slate-400 px-1.5 text-xs font-medium text-slate-700 dark:border-slate-500 dark:text-slate-300">
        few plays
      </span>
      <Tip label="Why is this marked few plays?">
        Based on {ratedPlays} rated {ratedPlays === 1 ? "play" : "plays"}, fewer than {LOW_RATING_MIN_PLAYS}. A rating
        moves most in its first plays, so it is not settled yet. The rating itself is unchanged.
      </Tip>
    </span>
  );
}

/** A rating, muted with the "few plays" marker when it rests on few rated plays; a dash when unrated. */
export function RatingValue({ rating, ratedPlays }: { rating: number | null; ratedPlays: number }) {
  if (rating === null) return <>–</>;
  const low = isLowRatingSample(ratedPlays);
  return (
    <span className={low ? MUTED : undefined}>
      {rating.toFixed(1)}
      {low && <RatingFewPlays ratedPlays={ratedPlays} />}
    </span>
  );
}

/** The plays that could not be rated, as words, only the non-zero reasons. */
function skippedRatingText(s: RatingsOut["skipped"]): string | undefined {
  const parts = [
    s.no_order > 0 && `${s.no_order} with no order`,
    s.cooperative > 0 && `${s.cooperative} cooperative`,
    s.solo > 0 && `${s.solo} solo`,
  ].filter((x): x is string => typeof x === "string");
  return parts.length ? parts.join(", ") : undefined;
}

export interface RatingPoint {
  /** ISO time of the play. */
  at: string;
  rating: number;
}

const DATE = (iso: string) =>
  new Date(iso).toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });

/** Layout of the line chart, in SVG user units. */
const W = 640;
const H = 220;
const L = 48;
const R = 16;
const T = 12;
const B = 30;

/** Ticks at a round step from the lowest to the highest rating, at least 20 points apart. */
function scale(values: number[]): { lo: number; hi: number } {
  const min = Math.min(...values);
  const max = Math.max(...values);
  let lo = Math.floor((min - 5) / 10) * 10;
  let hi = Math.ceil((max + 5) / 10) * 10;
  if (hi - lo < 20) {
    const mid = (lo + hi) / 2;
    lo = mid - 10;
    hi = mid + 10;
  }
  return { lo, hi };
}

/**
 * A line of the rating over time (the x axis is the play time). Marks and the line use the one colour-safe
 * hue; the values are in the accessible summary and in a "Show data as table" disclosure.
 */
export function RatingChart({ title, points }: { title: string; points: RatingPoint[] }) {
  if (points.length === 0) return <p className="text-sm text-slate-500">No rated plays.</p>;

  const { lo, hi } = scale(points.map((p) => p.rating));
  const times = points.map((p) => Date.parse(p.at));
  const t0 = Math.min(...times);
  const t1 = Math.max(...times);
  const x = (t: number) => (t1 === t0 ? L + (W - L - R) / 2 : L + ((t - t0) / (t1 - t0)) * (W - L - R));
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const coords = points.map((p, i) => ({ x: x(times[i]!), y: y(p.rating), p }));
  const path = coords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(" ");
  const ticks = [lo, (lo + hi) / 2, hi];

  const first = points[0]!.rating;
  const last = points[points.length - 1]!.rating;
  const summary =
    `${title}. ${points.length} rated ${points.length === 1 ? "play" : "plays"}, from ${first.toFixed(1)} to ` +
    `${last.toFixed(1)}, lowest ${Math.min(...points.map((p) => p.rating)).toFixed(1)}, highest ` +
    `${Math.max(...points.map((p) => p.rating)).toFixed(1)}.`;

  return (
    <figure className={card}>
      <figcaption className="mb-2 font-semibold">{title}</figcaption>
      <div role="img" aria-label={summary}>
        <svg aria-hidden="true" viewBox={`0 0 ${W} ${H}`} className="h-auto w-full text-xs">
          {ticks.map((v) => (
            <g key={v}>
              <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} className="stroke-slate-200 dark:stroke-slate-800" />
              <text x={L - 6} y={y(v)} dy="0.35em" textAnchor="end" className="fill-slate-600 dark:fill-slate-400">
                {Math.round(v)}
              </text>
            </g>
          ))}
          <path d={path} fill="none" strokeWidth={2} className="stroke-[#0072B2] dark:stroke-[#56B4E9]" />
          {coords.map((c, i) => (
            <circle key={i} cx={c.x} cy={c.y} r={3} className="fill-[#0072B2] dark:fill-[#56B4E9]" />
          ))}
          <text x={L} y={H - 8} className="fill-slate-600 dark:fill-slate-400">
            {DATE(points[0]!.at)}
          </text>
          <text x={W - R} y={H - 8} textAnchor="end" className="fill-slate-600 dark:fill-slate-400">
            {DATE(points[points.length - 1]!.at)}
          </text>
        </svg>
      </div>
      <details className="mt-2 text-sm">
        <summary className="cursor-pointer text-slate-600 dark:text-slate-400">
          Show data as table<span className="sr-only">: {title}</span>
        </summary>
        <table className="mt-1 w-full max-w-sm text-left">
          <caption className="sr-only">{title}</caption>
          <thead>
            <tr>
              <th scope="col" className="py-1 pr-4 font-medium">
                Play date
              </th>
              <th scope="col" className="py-1 text-right font-medium">
                Rating
              </th>
            </tr>
          </thead>
          <tbody>
            {points.map((p, i) => (
              <tr key={i} className="border-t border-slate-200 dark:border-slate-800">
                <th scope="row" className="py-1 pr-4 font-normal">
                  {DATE(p.at)}
                </th>
                <td className="py-1 text-right tabular-nums">{p.rating.toFixed(1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

/** The leaderboard of a game stats page: everyone in the filtered plays, rated first, highest first. */
function RatingLeaderboard({ data }: { data: RatingsOut }) {
  const columns: Column<RatingRow>[] = [
    {
      id: "name",
      header: "Player",
      primary: true,
      sort: (r) => r.name.toLowerCase(),
      render: (r) => r.name,
    },
    {
      id: "rating",
      header: "Rating",
      numeric: true,
      sort: (r) => r.rating,
      render: (r) => <RatingValue rating={r.rating} ratedPlays={r.rated_plays} />,
    },
    {
      id: "change",
      header: "Change",
      numeric: true,
      sort: (r) => r.rating_change,
      render: (r) => formatChange(r.rating_change),
    },
    {
      id: "plays",
      header: "Rated plays",
      numeric: true,
      sort: (r) => r.rated_plays,
      render: (r) => r.rated_plays,
    },
  ];
  const skipped = skippedRatingText(data.skipped);
  return (
    <>
      <p className={hint}>
        Everyone starts at {START_RATING} in these plays. Each competitive play with a placement (a rank or a score for
        every player) moves the players in it: a player gains against those placed below them and loses against those
        above. Change is the rating minus {START_RATING}.{skipped && ` Not rated: ${skipped}.`}
      </p>
      <DataTable
        label="Player ratings"
        columns={columns}
        rows={data.players}
        rowKey={(r) => r.player_id}
        defaultSort={{ id: "rating", dir: "desc" }}
      />
    </>
  );
}

/** The ratings section of the game stats page, with the page's filters. */
export function GameRatings({ filters }: { filters: StatsFilter }) {
  const query = useRatings(filters);
  if (!query.data) {
    return query.isError ? <ErrorMessage error={query.error} /> : <Spinner label="Loading ratings" />;
  }
  if (query.data.players.length === 0) {
    return <p className="text-slate-600 dark:text-slate-400">No plays match these filters.</p>;
  }
  return <RatingLeaderboard data={query.data} />;
}

/**
 * One player's rating on the player stats page: the current rating (marked when it rests on few rated
 * plays), the change over the period, and the rating after each rated play.
 */
export function PlayerRating({ playerId, filters }: { playerId: number; filters: StatsFilter }) {
  const query = useRatings({ ...filters, playerId });
  if (!query.data) {
    return query.isError ? <ErrorMessage error={query.error} /> : <Spinner label="Loading rating" />;
  }
  const row = query.data.players.find((p) => p.player_id === playerId);
  if (!row || row.rated_plays === 0) {
    return (
      <div className="rounded-lg border border-dashed border-slate-300 p-6 dark:border-slate-700">
        <p className="text-slate-700 dark:text-slate-300">No rated plays yet.</p>
        <p className={hint}>
          A play is rated when it is competitive and has an order: at least two players, and a rank or a score for every
          player.
        </p>
      </div>
    );
  }
  const points = row.history.map((h) => ({
    at: h.played_at,
    rating: h.rating,
  }));
  return (
    <>
      <p className={hint}>
        Elo rating from {START_RATING} in these plays, moved by each rated play against the other players in it. Read it
        against the rest of the table on the game page, not on its own.
      </p>
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        <Tile label="Rating" sub={`Starts at ${START_RATING}`}>
          <RatingValue rating={row.rating} ratedPlays={row.rated_plays} />
        </Tile>
        <Tile label="Change over the period">{formatChange(row.rating_change)}</Tile>
        <Tile label="Rated plays">{row.rated_plays}</Tile>
      </dl>
      <RatingChart title={`Rating of ${row.name} over time`} points={points} />
      {row.history_sampled && (
        <p className={hint}>
          The chart shows {points.length} of {row.history_total} rated plays, evenly spaced.
        </p>
      )}
    </>
  );
}
