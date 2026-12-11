import { useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { useStats, type CountItem, type Stats } from "./api";
import { ColumnChart, HBarChart } from "./charts";
import { formatMinutes, humanize, periodLabel } from "./format";

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <dt className="text-sm text-slate-600 dark:text-slate-400">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

const toData = (items: CountItem[], label: (k: string) => string = (k) => k) =>
  items.map((i) => ({ label: label(i.key), value: i.count }));

function Recap({ stats }: { stats: Stats }) {
  const r = stats.recap;
  if (!r) return null;
  const lines = [
    `You completed ${r.completed_titles} title${r.completed_titles === 1 ? "" : "s"} in ${stats.year}.`,
    `You watched ${stats.totals.episodes_watched} episodes/films (${formatMinutes(stats.totals.minutes_watched)}) and read ${stats.totals.chapters_read} chapters.`,
    r.top_genre ? `Your top genre was ${r.top_genre}.` : null,
    r.highest_rated
      ? `Your highest rated title was ${r.highest_rated.title} (${r.highest_rated.score}/100).`
      : null,
    r.busiest_month
      ? `Your busiest month was ${periodLabel(r.busiest_month)}.`
      : null,
  ].filter(Boolean);
  return (
    <section
      aria-labelledby="recap-h"
      className="rounded-lg border border-brand-500 bg-brand-50 p-4 dark:bg-slate-900"
    >
      <h2 id="recap-h" className="font-semibold">
        {stats.year} recap
      </h2>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
        {lines.map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ul>
    </section>
  );
}

export function StatsView() {
  const [sp, setSp] = useSearchParams();
  const raw = Number(sp.get("year"));
  const year =
    Number.isInteger(raw) && raw >= 1900 && raw <= 2200 ? raw : undefined;
  const query = useStats(year);

  const setYear = (value: string) => {
    const next = new URLSearchParams(sp);
    if (value) next.set("year", value);
    else next.delete("year");
    setSp(next);
  };

  if (query.isPending) return <Spinner label="Loading stats" />;
  if (query.isError)
    return <ErrorMessage error={query.error} className="mt-4" />;
  const stats = query.data;
  const years =
    year && !stats.available_years.includes(year)
      ? [year, ...stats.available_years]
      : stats.available_years;
  const picker = (
    <div className="flex items-center gap-2">
      <label htmlFor="stats-year" className="text-sm">
        Period
      </label>
      <select
        id="stats-year"
        value={year ?? ""}
        onChange={(e) => setYear(e.target.value)}
        className="rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
      >
        <option value="">All time</option>
        {years.map((y) => (
          <option key={y} value={y}>
            {y}
          </option>
        ))}
      </select>
    </div>
  );

  if (stats.totals.entries === 0) {
    return (
      <div className="mt-4 space-y-4">
        {picker}
        <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-slate-600 dark:border-slate-700 dark:text-slate-400">
          {year
            ? `Nothing tracked in ${year} yet.`
            : "No stats yet. Add media to your library and track some progress to see them here."}
        </p>
      </div>
    );
  }

  const t = stats.totals;
  return (
    <div className="mt-4 space-y-4">
      {picker}
      <Recap stats={stats} />
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Tile label="Library entries" value={String(t.entries)} />
        <Tile label="Time watched" value={formatMinutes(t.minutes_watched)} />
        <Tile
          label="Episodes and films watched"
          value={String(t.episodes_watched)}
        />
        <Tile label="Chapters read" value={String(t.chapters_read)} />
        <Tile
          label="Mean score"
          value={t.mean_score === null ? "n/a" : `${t.mean_score}/100`}
        />
      </dl>
      <div className="grid gap-4 lg:grid-cols-2">
        <ColumnChart
          title={
            year
              ? `Units completed per month in ${year}`
              : "Units completed per year"
          }
          unit="units"
          data={stats.activity.map((a) => ({
            label: periodLabel(a.period),
            value: a.units,
          }))}
          shortLabel={(l) => l.slice(0, 3)}
        />
        <ColumnChart
          title="Score distribution"
          unit="entries"
          data={toData(stats.scores)}
          shortLabel={(l) => l}
        />
        <HBarChart
          title="Status"
          data={toData(stats.statuses, humanize)}
          unit="entries"
        />
        <HBarChart
          title="Media types"
          data={toData(stats.media_types, humanize)}
          unit="entries"
        />
        <HBarChart
          title="Top genres"
          data={toData(stats.genres)}
          unit="entries"
        />
        <HBarChart
          title="Top studios"
          data={toData(stats.studios)}
          unit="entries"
        />
        <HBarChart
          title="Top authors"
          data={toData(stats.authors)}
          unit="entries"
        />
      </div>
    </div>
  );
}
