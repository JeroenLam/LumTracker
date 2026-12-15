import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { useJob, type Job } from "./api";

function Report({ job }: { job: Job }) {
  const report = job.report;
  if (!report) return null;
  return (
    <div className="space-y-3">
      <dl aria-label="Import result" className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        {(
          [
            ["Added", report.created],
            ["Updated", report.updated],
            ["Skipped", report.skipped],
            ["Unmatched", report.unmatched],
            ["Failed", report.failed],
          ] as const
        ).map(([label, value]) => (
          <div key={label} className="rounded-md border border-slate-200 px-3 py-2 dark:border-slate-800">
            <dt className="text-xs text-slate-500">{label}</dt>
            <dd className="text-xl font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      {report.games && (
        <p aria-label="Games result" className="text-sm text-slate-600 dark:text-slate-400">
          Games: {report.games.games_created} games, {report.games.players_created} players and{" "}
          {report.games.plays_created} plays added; {report.games.plays_updated} plays updated,{" "}
          {report.games.plays_skipped} left as they were
          {report.games.plays_invalid > 0 ? `, ${report.games.plays_invalid} could not be restored` : ""}.
        </p>
      )}
      {report.bgg && (
        <p className="text-sm text-slate-600 dark:text-slate-400">
          BoardGameGeek {report.bgg.username}: {report.bgg.games_created} games and{" "}
          {report.bgg.plays_created} plays added, {report.bgg.players_created} new players
          {report.bgg.truncated ? " (the history was longer than the import limit)" : ""}.
        </p>
      )}
      {report.problems.length > 0 && (
        <details open className="rounded-md border border-slate-200 dark:border-slate-800">
          <summary className="cursor-pointer px-3 py-2 text-sm font-medium">
            Entries that were not imported ({report.problems.length})
          </summary>
          <ul className="space-y-1 border-t border-slate-200 px-3 py-2 text-sm dark:border-slate-800">
            {report.problems.map((p) => (
              <li key={p.index}>
                <span className="font-medium">{p.title}</span>{" "}
                <span className="text-slate-500">
                  {p.outcome}: {p.reason}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {report.warnings.length > 0 && (
        <details className="rounded-md border border-slate-200 dark:border-slate-800">
          <summary className="cursor-pointer px-3 py-2 text-sm font-medium">
            Warnings ({report.warnings.length})
          </summary>
          <ul className="list-disc border-t border-slate-200 py-2 pl-8 pr-3 text-sm dark:border-slate-800">
            {report.warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

/** Step 4: live progress of the background import, then the final report. */
export function ProgressStep({
  jobId,
  pollMs,
  onReset,
}: {
  jobId: string;
  pollMs?: number;
  onReset: () => void;
}) {
  const query = useJob(jobId, pollMs);
  const job = query.data;
  if (query.isError) return <ErrorMessage error={query.error} />;
  if (!job) return <Spinner label="Starting import" />;

  const { total, processed } = job.counters;
  const percent = total > 0 ? Math.round((processed / total) * 100) : 0;
  const finished = job.state === "done" || job.state === "failed";
  return (
    <div className="space-y-4">
      <div>
        <div className="flex justify-between text-sm">
          <span>
            {job.state === "failed"
              ? "Import failed"
              : job.state === "done"
                ? "Import finished"
                : "Importing..."}
          </span>
          <span>
            {processed} / {total}
          </span>
        </div>
        <div
          role="progressbar"
          aria-label="Import progress"
          aria-valuemin={0}
          aria-valuemax={total}
          aria-valuenow={processed}
          className="mt-1 h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
        >
          <div className="h-full bg-brand-600 transition-all" style={{ width: `${percent}%` }} />
        </div>
        <p className="mt-1 text-xs text-slate-500">
          {job.counters.imported} imported, {job.counters.skipped} skipped, {job.counters.unmatched}{" "}
          unmatched, {job.counters.failed} failed
        </p>
      </div>
      {job.state === "failed" && <ErrorMessage error={new Error(job.error ?? "The import failed")} />}
      <Report job={job} />
      {finished && (
        <button
          type="button"
          onClick={onReset}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm dark:border-slate-700"
        >
          Import another list
        </button>
      )}
    </div>
  );
}
