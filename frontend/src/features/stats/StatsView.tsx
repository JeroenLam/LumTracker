import { useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { mediaType } from "@/config/mediaTypes";
import { mediaTypesOfModule, type ModuleId } from "@/modules/registry";
import { useCurrentModule } from "@/modules/useCurrentModule";
import { useStats, type Category, type CountItem, type Stats } from "./api";
import { ColumnChart, HBarChart } from "./charts";
import { formatMinutes, humanize, periodLabel } from "./format";

type BookRef = NonNullable<Stats["books"]["longest"]>;

/** The Okabe-Ito blue of the charts, for the reading progress bars. */
const BAR = "bg-[#0072B2] dark:bg-[#56B4E9]";

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <dt className="text-sm text-slate-600 dark:text-slate-400">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

/** A book as a tile: the title (it can be long) and its page count underneath. */
function BookTile({ label, book }: { label: string; book: BookRef | null }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <dt className="text-sm text-slate-600 dark:text-slate-400">{label}</dt>
      <dd className="mt-1 min-w-0">
        {book ? (
          <>
            <span className="block truncate text-lg font-semibold" title={book.title}>
              {book.title}
            </span>
            <span className="text-sm tabular-nums text-slate-600 dark:text-slate-400">
              {book.pages} pages
            </span>
          </>
        ) : (
          <span className="text-lg font-semibold">n/a</span>
        )}
      </dd>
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
  const b = r.books;
  const plural = (n: number, one: string, many: string) =>
    `${n} ${n === 1 ? one : many}`;
  const bookLines = [
    `You finished ${plural(b.finished, "book", "books")} in ${stats.year}.`,
    `You read ${plural(stats.totals.pages_read, "page", "pages")}.`,
    b.top_genre ? `Your top book genre was ${b.top_genre}.` : null,
    b.highest_rated
      ? `Your highest rated book was ${b.highest_rated.title} (${b.highest_rated.score}/100).`
      : null,
    b.busiest_month
      ? `Your busiest reading month was ${periodLabel(b.busiest_month)}.`
      : null,
  ];
  const lines =
    type === "book"
      ? bookLines
      : [
          `You completed ${r.completed_titles} title${r.completed_titles === 1 ? "" : "s"} in ${stats.year}.`,
          f.watched
            ? `You watched ${stats.totals.episodes_watched} ${type === "movie" ? "movies" : "episodes/films"} (${formatMinutes(stats.totals.minutes_watched)}).`
            : null,
          f.chapters ? `You read ${stats.totals.chapters_read} chapters.` : null,
          f.pages ? `You read ${stats.totals.pages_read} pages.` : null,
          b.finished > 0
            ? `You finished ${plural(b.finished, "book", "books")}.`
            : null,
          r.top_genre ? `Your top genre was ${r.top_genre}.` : null,
          r.highest_rated
            ? `Your highest rated title was ${r.highest_rated.title} (${r.highest_rated.score}/100).`
            : null,
          r.busiest_month
            ? `Your busiest month was ${periodLabel(r.busiest_month)}.`
            : null,
        ];
  const shown = lines.filter(Boolean);
  return (
    <section
      aria-labelledby="recap-h"
      className="rounded-lg border border-brand-500 bg-brand-50 p-4 dark:bg-slate-900"
    >
      <h2 id="recap-h" className="font-semibold">
        {stats.year} recap
      </h2>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
        {shown.map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ul>
    </section>
  );
}

/** What is being read: the page reached, the pages left when the length is known. */
function readingText(r: Stats["books"]["currently_reading"][number]): string {
  if (r.pages === null || r.pages_left === null)
    return `${r.progress} pages read, length unknown`;
  return `${r.progress} of ${r.pages} pages, ${r.pages_left} left`;
}

function ReadingNow({ books }: { books: Stats["books"] }) {
  const shown = books.currently_reading;
  return (
    <section
      aria-labelledby="reading-h"
      className="rounded-lg border border-slate-200 bg-white p-4 lg:col-span-2 dark:border-slate-800 dark:bg-slate-900"
    >
      <h2 id="reading-h" className="font-semibold">
        Reading now
      </h2>
      {shown.length === 0 ? (
        <p className="mt-2 text-sm text-slate-500">No book in progress.</p>
      ) : (
        <>
          <ul className="mt-2 divide-y divide-slate-200 dark:divide-slate-800">
            {shown.map((r) => (
              <li key={r.media_id} className="py-2">
                <div className="truncate font-medium" title={r.title}>
                  {r.title}
                </div>
                <div className="text-sm tabular-nums text-slate-600 dark:text-slate-400">
                  {readingText(r)}
                </div>
                {r.pages !== null && r.pages > 0 && (
                  <div
                    aria-hidden="true"
                    className="mt-1 h-2 rounded-sm bg-slate-100 dark:bg-slate-800"
                  >
                    <div
                      className={`h-2 rounded-sm ${BAR}`}
                      style={{
                        width: `${Math.min(100, (r.progress / r.pages) * 100)}%`,
                      }}
                    />
                  </div>
                )}
              </li>
            ))}
          </ul>
          {books.reading_count > shown.length && (
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
              Showing {shown.length} of {books.reading_count} books in progress.
            </p>
          )}
        </>
      )}
    </section>
  );
}

/**
 * The book charts of the Books tab. Finished books and pages are counted per month (with a
 * year) or per year (all time); ratings, authors and genres are those of the finished books.
 */
function BookCharts({ stats, year }: { stats: Stats; year?: number }) {
  const b = stats.books;
  const when = year ? `per month in ${year}` : "per year";
  // Month labels are cut to three letters; year labels must stay whole.
  const short = year ? (l: string) => l.slice(0, 3) : (l: string) => l;
  return (
    <>
      <ColumnChart
        title={`Books finished ${when}`}
        unit="books"
        data={b.activity.map((a) => ({
          label: periodLabel(a.period),
          value: a.finished,
        }))}
        shortLabel={short}
      />
      <ColumnChart
        title={`Pages read ${when}`}
        unit="pages"
        data={b.activity.map((a) => ({
          label: periodLabel(a.period),
          value: a.pages,
        }))}
        shortLabel={short}
      />
      <ColumnChart
        title={
          b.mean_rating === null
            ? "Ratings of finished books"
            : `Ratings of finished books (mean ${b.mean_rating}/100)`
        }
        unit="books"
        data={toData(b.rating_distribution)}
        shortLabel={(l) => l}
      />
      <ReadingNow books={b} />
      <HBarChart
        title="Status"
        data={toData(stats.statuses, humanize)}
        unit="entries"
      />
      <HBarChart
        title="Top authors (finished books)"
        data={toData(b.top_authors)}
        unit="books"
      />
      <HBarChart
        title="Top genres (finished books)"
        data={toData(b.top_genres)}
        unit="books"
      />
    </>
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
  // The book tiles show on the Books tab and on All once the library has a book.
  const books =
    type === "book" ||
    (!type && stats.categories.some((c) => c.media_type === "book" && c.entries > 0));
  const tiles = [
    <Tile key="entries" label="Library entries" value={String(t.entries)} />,
    f.watched && (
      <Tile key="time" label="Time watched" value={formatMinutes(t.minutes_watched)} />
    ),
    f.watched && (
      <Tile
        key="episodes"
        label={type === "movie" ? "Movies watched" : "Episodes and films watched"}
        value={String(t.episodes_watched)}
      />
    ),
    f.chapters && (
      <Tile key="chapters" label="Chapters read" value={String(t.chapters_read)} />
    ),
    f.pages && <Tile key="pages" label="Pages read" value={String(t.pages_read)} />,
    books && (
      <Tile key="finished" label="Books finished" value={String(t.books_finished)} />
    ),
    <Tile
      key="score"
      label="Mean score"
      value={t.mean_score === null ? "n/a" : `${t.mean_score}/100`}
    />,
  ].filter(Boolean);
  const columns: Record<number, string> = {
    3: "lg:grid-cols-3",
    4: "lg:grid-cols-4",
    5: "lg:grid-cols-5",
    6: "lg:grid-cols-6",
    7: "lg:grid-cols-7",
  };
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
      <dl className={`grid grid-cols-2 gap-3 ${columns[tiles.length] ?? "lg:grid-cols-7"}`}>
        {tiles}
      </dl>
      {type === "book" && (
        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <BookTile label="Longest book" book={stats.books.longest} />
          <BookTile label="Shortest book" book={stats.books.shortest} />
          <Tile
            label="Average pages (finished)"
            value={
              stats.books.average_pages === null
                ? "n/a"
                : `${stats.books.average_pages} pages`
            }
          />
        </dl>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        {type === "book" ? (
          <BookCharts stats={stats} year={year} />
        ) : (
          <>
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
          </>
        )}
      </div>
    </div>
  );
}
