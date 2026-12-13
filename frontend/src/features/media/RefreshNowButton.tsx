import { errorMessage } from "@/api/client";
import { useRefreshMedia } from "@/features/refresh/api";

/** Re-fetch this item from its sources now (ignores refresh schedules and caches). */
export function RefreshNowButton({ mediaId }: { mediaId: number }) {
  const refresh = useRefreshMedia(mediaId);
  return (
    <div className="space-y-1">
      <button
        type="button"
        disabled={refresh.isPending}
        onClick={() => refresh.mutate()}
        title="Re-fetch from the sources now, ignoring schedules and caches"
        className="rounded-md border border-slate-300 px-2.5 py-1 text-sm hover:bg-slate-100 disabled:opacity-60 dark:border-slate-700 dark:hover:bg-slate-800"
      >
        {refresh.isPending ? "Refreshing…" : "Refresh now"}
      </button>
      <div aria-live="polite" className="text-sm">
        {refresh.isError && (
          <p role="alert" className="text-red-700 dark:text-red-300">
            Refresh failed: {errorMessage(refresh.error)}
          </p>
        )}
        {refresh.isSuccess && (
          <p className="text-emerald-700 dark:text-emerald-400">Refreshed from the sources.</p>
        )}
      </div>
    </div>
  );
}
