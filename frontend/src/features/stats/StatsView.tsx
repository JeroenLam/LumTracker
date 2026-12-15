import { useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { mediaType } from "@/config/mediaTypes";
import { mediaTypesOfModule, type ModuleId } from "@/modules/registry";
import { useCurrentModule } from "@/modules/useCurrentModule";
import { useStats, type Category, type CountItem, type Stats } from "./api";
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

/**
 * Which consumption figures make sense: manga is chapters only, books pages only, everything
 * else is watched.
 */
function figures(type: string | undefined, pagesRead = 0) {
  const chapters = type ? mediaType(type).unit.plural === "chapters" : true;
  const pages = type ? mediaType(type).unit.plural === "pages" : pagesRead > 0;
  return { chapters, pages, watched: type ? !chapters && !pages : true };
}

function Breakdown({
  module,
  categories,
  onPick,
}: {
  module: ModuleId;
  categories: Category[];
  onPick: (id: string) => void;
}) {
  const rows = mediaTypesOfModule(module).map((t) => ({
    t,
    c: categories.find((c) => c.media_type === t.id),
  })).filter((r) => r.c && r.c.entries > 0);
  return (
    <section
      aria-labelledby="breakdown-h"
      className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
    >
      <h2 id="breakdown-h" className="font-semibold">
        By category
      </h2>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left text-slate-600 dark:text-slate-400">
            <tr>
              <th scope="col" className="py-1 pr-3 font-medium">
                Category
              </th>
              <th scope="col" className="py-1 pr-3 text-right font-medium">
                Entries
              </th>
              <th scope="col" className="py-1 pr-3 text-right font-medium">
                Units
              </th>
              <th scope="col" className="py-1 pr-3 text-right font-medium">
                Time watched
              </th>
              <th scope="col" className="py-1 text-right font-medium">
                Mean score
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ t, c }) =>
              c ? (
                <tr
                  key={t.id}
                  className="border-t border-slate-200 dark:border-slate-800"
                >
                  <th scope="row" className="py-1.5 pr-3 text-left font-medium">
                    <button
                      type="button"
                      onClick={() => onPick(t.id)}
                      className="text-brand-700 underline-offset-2 hover:underline dark:text-brand-500"
                    >
                      {t.label}
                    </button>
                  </th>
                  <td className="py-1.5 pr-3 text-right">{c.entries}</td>
                  <td className="py-1.5 pr-3 text-right">
                    {c.units} {c.units === 1 ? t.unit.singular : t.unit.plural}
                  </td>
                  <td className="py-1.5 pr-3 text-right">
                    {figures(t.id).watched ? formatMinutes(c.minutes) : "–"}
                  </td>
                  <td className="py-1.5 text-right">
                    {c.mean_score === null ? "n/a" : `${c.mean_score}/100`}
                  </td>
                </tr>
              ) : null,
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Recap({ stats, type }: { stats: Stats; type?: string }) {
  const r = stats.recap;
  if (!r) return null;
  const f = figures(type, stats.totals.pages_read);
  const lines = [
    `You completed ${r.completed_titles} title${r.completed_titles === 1 ? "" : "s"} in ${stats.year}.`,
    f.watched
      ? `You watched ${stats.totals.episodes_watched} ${type === "movie" ? "movies" : "episodes/films"} (${formatMinutes(stats.totals.minutes_watched)}).`
      : null,
    f.chapters ? `You read ${stats.totals.chapters_read} chapters.` : null,
    f.pages ? `You read ${stats.totals.pages_read} pages.` : null,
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
  const rawType = sp.get("type") ?? "";
  const module = useCurrentModule().id;
  const type = mediaTypesOfModule(module).some((t) => t.id === rawType) ? rawType : undefined;
  const query = useStats(year, type);

  const setParam = (key: string, value: string) => {
    const next = new URLSearchParams(sp);
    if (value) next.set(key, value);
    else next.delete(key);
    setSp(next);
  };
  const setYear = (value: string) => setParam("year", value);

  if (query.isPending) return <Spinner label="Loading stats" />;
  if (query.isError)
    return <ErrorMessage error={query.error} className="mt-4" />;
  const stats = query.data;
  const years =
    year && !stats.available_years.includes(year)
      ? [year, ...stats.available_years]
      : stats.available_years;
  const tabs = [
    { id: "", label: "All" },
    ...mediaTypesOfModule(module).filter(
      (t) =>
        t.id === type ||
        stats.categories.some((c) => c.media_type === t.id && c.entries > 0),
    ),
  ];
  const picker = (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div
        role="group"
        aria-label="Media type"
        className="-mx-4 flex gap-1.5 overflow-x-auto px-4 pb-1 sm:mx-0 sm:px-0"
      >
        {tabs.map((t) => {
          const active = (type ?? "") === t.id;
          return (
            <button
              key={t.id || "all"}
              type="button"
              aria-pressed={active}
              onClick={() => setParam("type", t.id)}
              className={`shrink-0 rounded-full border px-3 py-1 text-sm ${
                active
                  ? "border-brand-600 bg-brand-600 text-white"
                  : "border-slate-300 text-slate-600 hover:bg-slate-200 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              {t.label}
            </button>
          );
        })}
      </div>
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
    </div>
  );

  if (stats.totals.entries === 0) {
    return (
      <div className="mt-4 space-y-4">
        {picker}
        <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-slate-600 dark:border-slate-700 dark:text-slate-400">
          {year
            ? `Nothing tracked in ${year}${type ? ` for ${mediaType(type).label}` : ""} yet.`
            : type
              ? `No ${mediaType(type).label} stats yet.`
              : "No stats yet. Add media to your library and track some progress to see them here."}
        </p>
      </div>
    );
  }

  const t = stats.totals;
  const f = figures(type, t.pages_read);
  const tileCount = 2 + (f.watched ? 2 : 0) + (f.chapters ? 1 : 0) + (f.pages ? 1 : 0);
  return (
    <div className="mt-4 space-y-4">
      {picker}
      <Recap stats={stats} type={type} />
      {!type && (
        <Breakdown
          module={module}
          categories={stats.categories}
          onPick={(id) => setParam("type", id)}
        />
      )}
      <dl
        className={`grid grid-cols-2 gap-3 ${tileCount === 6 ? "lg:grid-cols-6" : tileCount === 5 ? "lg:grid-cols-5" : tileCount === 4 ? "lg:grid-cols-4" : "lg:grid-cols-3"}`}
      >
        <Tile label="Library entries" value={String(t.entries)} />
        {f.watched && (
          <Tile label="Time watched" value={formatMinutes(t.minutes_watched)} />
        )}
        {f.watched && (
          <Tile
            label={
              type === "movie" ? "Movies watched" : "Episodes and films watched"
            }
            value={String(t.episodes_watched)}
          />
        )}
        {f.chapters && (
          <Tile label="Chapters read" value={String(t.chapters_read)} />
        )}
        {f.pages && <Tile label="Pages read" value={String(t.pages_read)} />}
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
        {!type && (
          <HBarChart
            title="Media types"
            data={toData(stats.media_types, humanize)}
            unit="entries"
          />
        )}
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
