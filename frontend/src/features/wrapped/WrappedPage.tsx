import { useMemo } from "react";
import { Navigate, useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { PageTitle } from "@/components/PageTitle";
import { Spinner } from "@/components/Spinner";
import { ColumnChart } from "@/features/stats/charts";
import { useWrapped, type CategoryWrapped, type Wrapped } from "./api";
import { CATEGORY_INFO, countOf, monthNames, parseYear, type MonthNames } from "./format";

const card = "rounded-lg border border-slate-200 p-4 dark:border-slate-800";

/** The year the page shows: the URL's when the API has it, else the newest year with activity. */
function targetYear(data: Wrapped): number {
  if (data.years.length > 0 && !data.years.includes(data.year)) return data.years[0] ?? data.year;
  return data.year;
}

/** Total of each month over all categories, in the same shape as a category. */
function sumMonths(categories: CategoryWrapped[]): number[] {
  return Array.from({ length: 12 }, (_, i) => categories.reduce((sum, c) => sum + (c.months[i] ?? 0), 0));
}

function busiestLabel(c: CategoryWrapped, names: MonthNames): string | null {
  if (c.busiest_month === null) return null;
  const count = c.months[c.busiest_month - 1] ?? 0;
  return `Busiest: ${names.long[c.busiest_month - 1] ?? ""}, ${countOf(count, CATEGORY_INFO[c.category].unit)}`;
}

function CategorySection({ c, year, names }: { c: CategoryWrapped; year: number; names: MonthNames }) {
  const info = CATEGORY_INFO[c.category];
  const id = `wrapped-${c.category}`;
  const busiest = busiestLabel(c, names);
  return (
    <section aria-labelledby={id} className={`${card} flex flex-col gap-3 bg-white dark:bg-slate-900`} data-testid={`wrapped-card-${c.category}`}>
      <div>
        <h2 id={id} className="text-lg font-semibold">
          {info.label}
        </h2>
        <p className="text-2xl font-semibold tabular-nums">{countOf(c.total, info.unit)}</p>
        {busiest ? <p className="text-sm text-slate-600 dark:text-slate-400">{busiest}</p> : null}
      </div>
      {c.total === 0 ? (
        <p className="rounded-md border border-dashed border-slate-300 p-3 text-sm text-slate-500 dark:border-slate-700 dark:text-slate-400">
          Nothing in {year}.
        </p>
      ) : (
        <div className="min-w-0">
          <ColumnChart
            title={`${info.label} by month in ${year}`}
            unit={info.unit.plural}
            data={c.months.map((value, i) => ({ label: names.long[i] ?? String(i + 1), value }))}
            shortLabel={(label) => names.short[names.long.indexOf(label)] ?? label}
          />
        </div>
      )}
    </section>
  );
}

/** The Wrapped page: one year of activity per category, with the year kept in the URL. */
export function WrappedPage() {
  const [params, setParams] = useSearchParams();
  const requested = parseYear(params.get("year"));
  const wrapped = useWrapped(requested);
  const names = useMemo(() => monthNames(), []);

  if (wrapped.isPending) return <Spinner label="Loading your Wrapped" />;
  if (wrapped.isError) return <ErrorMessage error={wrapped.error} className="mt-4" />;
  const data = wrapped.data;

  const year = targetYear(data);
  if (requested !== year) return <Navigate to={{ search: `?year=${year}` }} replace />;

  const grand = data.categories.reduce((sum, c) => sum + c.total, 0);
  const active = data.categories.filter((c) => c.total > 0).length;
  const monthTotals = sumMonths(data.categories);
  const peak = grand === 0 ? -1 : monthTotals.indexOf(Math.max(...monthTotals));

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <PageTitle>Wrapped</PageTitle>
        {data.years.length > 0 ? (
          <label className="flex items-center gap-2 text-sm font-medium">
            Year
            <select
              value={data.year}
              onChange={(e) => setParams({ year: e.target.value })}
              className="rounded-md border border-slate-300 bg-white px-2 py-1 dark:border-slate-700 dark:bg-slate-900"
            >
              {data.years.map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </div>

      {data.years.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-slate-600 dark:border-slate-700 dark:text-slate-400">
          No activity is recorded yet. Progress you make from now on shows up here.
        </p>
      ) : null}

      <section aria-labelledby="wrapped-highlights" className="space-y-3">
        <h2 id="wrapped-highlights" className="text-lg font-semibold">
          Highlights
        </h2>
        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3" data-testid="wrapped-highlights">
          <div className={card}>
            <dt className="text-sm text-slate-600 dark:text-slate-400">Total in {data.year}</dt>
            <dd className="text-xl font-semibold tabular-nums">{grand.toLocaleString()}</dd>
          </div>
          <div className={card}>
            <dt className="text-sm text-slate-600 dark:text-slate-400">Categories with activity</dt>
            <dd className="text-xl font-semibold tabular-nums">
              {active} of {data.categories.length}
            </dd>
          </div>
          <div className={card}>
            <dt className="text-sm text-slate-600 dark:text-slate-400">Busiest month overall</dt>
            <dd className="text-xl font-semibold">{peak < 0 ? "None" : names.long[peak]}</dd>
          </div>
        </dl>
      </section>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {data.categories.map((c) => (
          <CategorySection key={c.category} c={c} year={data.year} names={names} />
        ))}
      </div>
    </section>
  );
}
