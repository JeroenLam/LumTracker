import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { DataTable, type Column } from "./DataTable";
import { usePlayerComparisons, type StatsFilter } from "./statsApi";
import { pct } from "./statsFormat";
import { hint } from "./ui";

type Comparisons = NonNullable<ReturnType<typeof usePlayerComparisons>["data"]>;
type Row = Comparisons["comparisons"][number];

/** The left-out plays as words, only the non-zero reasons: "1 solo, 2 cooperative". */
function skippedText(s: Comparisons["skipped"]): string | undefined {
  const parts = [
    s.no_order > 0 && `${s.no_order} with no order`,
    s.cooperative > 0 && `${s.cooperative} cooperative`,
    s.solo > 0 && `${s.solo} solo`,
  ].filter((x): x is string => typeof x === "string");
  return parts.length ? parts.join(", ") : undefined;
}

/** "3 (50%)": the count with its share of the compared plays. */
function countAndRate(count: number, rate: number | null) {
  return rate === null ? `${count}` : `${count} (${pct(rate)})`;
}

const columns: Column<Row>[] = [
  {
    id: "name",
    header: "Player",
    primary: true,
    render: (r) => r.name,
    sort: (r) => r.name,
  },
  {
    id: "compared",
    header: "Shared plays",
    numeric: true,
    render: (r) => r.plays_compared,
    sort: (r) => r.plays_compared,
  },
  {
    id: "higher",
    header: "Finished above",
    numeric: true,
    render: (r) => countAndRate(r.higher, r.higher_rate),
    sort: (r) => r.higher_rate,
  },
  {
    id: "lower",
    header: "Finished below",
    numeric: true,
    render: (r) => countAndRate(r.lower, r.lower_rate),
    sort: (r) => r.lower_rate,
  },
  {
    id: "equal",
    header: "Level",
    numeric: true,
    render: (r) => r.equal,
    sort: (r) => r.equal,
  },
];

/**
 * How often each other player finished above or below `playerId` over their shared plays. The
 * rates are over the shared plays where both have a position; ties count as "level".
 */
export function FinishingComparison({
  playerId,
  name,
  filters,
}: {
  playerId: number;
  name: string;
  filters: StatsFilter;
}) {
  const query = usePlayerComparisons({ ...filters, playerId });
  if (!query.data) {
    return query.isError ? (
      <ErrorMessage error={query.error} />
    ) : (
      <Spinner label="Loading finishing comparisons" />
    );
  }
  const data = query.data;
  if (data.comparisons.length === 0) {
    return (
      <p className="text-slate-600 dark:text-slate-400">
        No shared plays with an order match these filters.
      </p>
    );
  }
  const skipped = skippedText(data.skipped);
  return (
    <>
      <p className={hint}>
        Of the plays {name} shared with each player, how often that player
        finished above or below {name}. Level means the same place. Cooperative,
        solo and unordered plays are left out.
        {skipped && ` Left out: ${skipped}.`}
      </p>
      <DataTable
        label={`Finishing comparisons with ${name}`}
        columns={columns}
        rows={data.comparisons}
        rowKey={(r) => r.player_id}
        defaultSort={{ id: "compared", dir: "desc" }}
      />
    </>
  );
}
