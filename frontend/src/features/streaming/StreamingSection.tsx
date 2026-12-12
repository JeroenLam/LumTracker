import { errorMessage } from "@/api/client";
import { Spinner } from "@/components/Spinner";
import { usePreferences } from "@/features/preferences/api";
import { useSetWatchRegion } from "./api";
import { RegionSelect } from "./RegionSelect";

/** Settings > Streaming: the country "where to watch" is shown for (saved at once). */
export function StreamingSection() {
  const prefs = usePreferences();
  const set = useSetWatchRegion();
  return (
    <section aria-labelledby="streaming-heading" className="space-y-3">
      <h2 id="streaming-heading" className="text-xl font-semibold">
        Streaming
      </h2>
      {prefs.isPending && <Spinner label="Loading region" />}
      {prefs.isError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          Could not load your region.
        </p>
      )}
      {prefs.data && (
        <div className="space-y-1">
          <RegionSelect
            id="watch-region-setting"
            label="Region"
            value={prefs.data.watch_region ?? null}
            disabled={set.isPending}
            onChange={(r) => set.mutate(r)}
          />
          <p className="text-sm text-slate-600 dark:text-slate-400">
            Where movies and series can be streamed, rented or bought is shown
            for this country. Streaming data provided by JustWatch.
          </p>
          {set.isError && (
            <p role="alert" className="text-sm text-red-700 dark:text-red-300">
              Could not save: {errorMessage(set.error)}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
