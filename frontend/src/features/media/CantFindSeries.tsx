import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { FormSheet } from "@/components/FormSheet";
import { useModulePath } from "@/modules/useCurrentModule";
import { ManualSeriesForm } from "./ManualSeriesForm";
import type { SeriesMediaType } from "./manualSeries";

/**
 * The search page's "Can't find it?" action on anime and series searches. Opens the manual series
 * form, prefilled with the search text; on success it opens the new series' page with a confirmation.
 */
export function CantFindSeries({ query, initialType }: { query: string; initialType: SeriesMediaType }) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const mp = useModulePath();
  return (
    <section
      aria-label="Can't find it?"
      className="rounded-lg border border-dashed border-slate-300 p-4 text-sm dark:border-slate-700"
    >
      <p className="font-medium">Can&rsquo;t find it?</p>
      <p className="mt-1 text-slate-600 dark:text-slate-400">
        An anime or series that no provider lists can still be tracked: add it by hand, with its seasons.
      </p>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(true)}
        className="mt-2 inline-flex min-h-11 items-center rounded-md border border-slate-300 px-4 font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
      >
        Add a series manually
      </button>
      {open && (
        <div className="mt-3">
          <FormSheet title="Add a series manually" onClose={() => setOpen(false)}>
            <ManualSeriesForm
              initialType={initialType}
              initialTitle={query}
              onCancel={() => setOpen(false)}
              onCreated={(id, warnings) =>
                navigate(mp(`/media/${id}`), {
                  state: {
                    flash: { message: "Series added. Add it to your library to track its episodes.", warnings },
                  },
                })
              }
            />
          </FormSheet>
        </div>
      )}
    </section>
  );
}
