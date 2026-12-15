import { useState } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import {
  useRefreshStatus,
  useStartRefresh,
  type RefreshJob,
  type RefreshScope,
} from "./api";

const SCOPES: { value: RefreshScope; label: string }[] = [
  { value: "manga", label: "Manga" },
  { value: "needs_update", label: "Manga without a MangaUpdates chapter" },
  { value: "anime", label: "Anime" },
  { value: "movie", label: "Movies" },
  { value: "series", label: "Series" },
  { value: "book", label: "Books" },
  { value: "all", label: "My whole library" },
];

function Counts({ job }: { job: RefreshJob }) {
  return (
    <dl
      aria-label="Refresh result"
      className="grid grid-cols-2 gap-2 sm:grid-cols-4"
    >
      {(
        [
          ["Processed", job.processed],
          ["Updated", job.updated],
          ["Unchanged", job.unchanged],
          ["Failed", job.failed],
        ] as const
      ).map(([label, value]) => (
        <div
          key={label}
          className="rounded-md border border-slate-200 px-3 py-2 dark:border-slate-800"
        >
          <dt className="text-xs text-slate-500">{label}</dt>
          <dd className="text-xl font-semibold">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Problems({ title, items, more }: { title: string; items: string[]; more?: number }) {
  if (items.length === 0) return null;
  return (
    <details open={title === "Errors"} className="rounded-md border border-slate-200 dark:border-slate-800">
      <summary className="cursor-pointer px-3 py-2 text-sm font-medium">
        {title} ({items.length}
        {more ? `, ${more} more not shown` : ""})
      </summary>
      <ul className="list-disc space-y-1 border-t border-slate-200 py-2 pl-8 pr-3 text-sm dark:border-slate-800">
        {items.map((m, i) => (
          <li key={i}>{m}</li>
        ))}
      </ul>
    </details>
  );
}

function Progress({ job }: { job: RefreshJob }) {
  const active = job.state === "pending" || job.state === "running";
  const percent =
    job.total > 0 ? Math.round((job.processed / job.total) * 100) : active ? 0 : 100;
  return (
    <div className="space-y-3">
      <div>
        <div className="flex justify-between text-sm">
          <span>
            {job.state === "failed"
              ? "Refresh failed"
              : active
                ? "Refreshing…"
                : "Refresh finished"}
          </span>
          <span>
            {job.processed} / {job.total}
          </span>
        </div>
        <div
          role="progressbar"
          aria-label="Refresh progress"
          aria-valuemin={0}
          aria-valuemax={job.total}
          aria-valuenow={job.processed}
          className="mt-1 h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
        >
          <div
            className="h-full bg-brand-600 transition-all"
            style={{ width: `${percent}%` }}
          />
        </div>
      </div>
      <Counts job={job} />
      {job.error && <ErrorMessage error={new Error(job.error)} />}
      <Problems title="Errors" items={job.errors} />
      <Problems title="Warnings" items={job.warnings} more={job.more_warnings} />
    </div>
  );
}

/**
 * Settings > Sources: re-fetch source data now, ignoring refresh schedules and provider caches.
 * One run at a time; progress survives navigating away because it is read from the server.
 */
export function RefreshSourceDataCard() {
  const status = useRefreshStatus();
  const start = useStartRefresh();
  const [scope, setScope] = useState<RefreshScope>("manga");
  const running = status.data?.running ?? false;
  const job = status.data?.job ?? null;
  const othersRun = running && job === null;

  return (
    <section
      aria-labelledby="refresh-heading"
      className="space-y-3 rounded-lg border border-slate-200 p-4 dark:border-slate-800"
    >
      <div>
        <h2 id="refresh-heading" className="text-xl font-semibold">
          Refresh source data
        </h2>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Re-fetches details, chapters and episodes from the sources right now,
          ignoring the normal refresh schedule and any cached responses. Use it
          after an upgrade or when something looks out of date. Sources you
          turned off are skipped, and no notifications are sent for what it
          finds. Sources are rate limited (MangaUpdates allows one request per
          second), so a large library can take several minutes; you can leave
          this page and come back.
        </p>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm">
          <span className="mb-1 block text-slate-600 dark:text-slate-400">
            What to refresh
          </span>
          <select
            value={scope}
            disabled={running}
            onChange={(e) => setScope(e.target.value as RefreshScope)}
            className="rounded-md border border-slate-300 bg-white px-2 py-1.5 dark:border-slate-700 dark:bg-slate-900"
          >
            {SCOPES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          disabled={running || start.isPending || status.isPending}
          onClick={() => start.mutate(scope)}
          className="rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60"
        >
          {running ? "Refreshing…" : start.isPending ? "Starting…" : "Start refresh"}
        </button>
      </div>
      <div aria-live="polite" className="space-y-3">
        {status.isPending && <Spinner label="Checking for a running refresh" />}
        {status.isError && <ErrorMessage error={status.error} />}
        {start.isError && <ErrorMessage error={start.error} />}
        {othersRun && (
          <p className="text-sm text-slate-600 dark:text-slate-400">
            A refresh started by another user is running. Only one can run at a
            time.
          </p>
        )}
        {job && <Progress job={job} />}
      </div>
    </section>
  );
}
