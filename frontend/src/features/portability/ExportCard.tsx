import { ErrorMessage } from "@/components/ErrorMessage";
import { useExport } from "./api";

/** One-click full backup of the user's library as a JSON file. */
export function ExportCard() {
  const exporter = useExport();
  return (
    <section aria-labelledby="export-heading" className="rounded-lg border border-slate-200 p-4 dark:border-slate-800">
      <h2 id="export-heading" className="text-lg font-semibold">
        Export
      </h2>
      <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
        Download your whole library (status, scores, progress, dates, notes and consumed episodes) as a
        LumTracker backup that you can restore here later.
      </p>
      <button
        type="button"
        onClick={() => exporter.mutate()}
        disabled={exporter.isPending}
        className="mt-3 rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500"
      >
        {exporter.isPending ? "Preparing..." : "Download backup"}
      </button>
      {exporter.isSuccess && (
        <p role="status" className="mt-2 text-sm text-emerald-700 dark:text-emerald-300">
          Saved {exporter.data}.
        </p>
      )}
      {exporter.isError && <ErrorMessage error={exporter.error} className="mt-2" />}
    </section>
  );
}
