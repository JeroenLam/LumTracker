import { useState } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import { formatPage } from "@/features/library/progress";
import { ProgressMeter } from "@/features/library/ProgressBar";
import { useIsMobile } from "@/ui/useUiMode";
import { useUpdateEntryDetail, type EntryDetail, type MediaDetail } from "./api";
import { clampPage } from "./bookPages";

const field =
  "w-24 rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900";
const btn =
  "min-h-11 rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 disabled:cursor-not-allowed disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800";
const primary = `${btn} border-brand-500 bg-brand-500 text-white hover:bg-brand-600 dark:border-brand-500`;

/**
 * The page counter of a book: the current page as a number, +1 and +10 steps, and "Mark finished"
 * (the last page and status completed). Every value is clamped to the page count when it is known.
 */
export function BookProgress({ media, entry }: { media: MediaDetail; entry: EntryDetail }) {
  const total = media.unit_count ?? null;
  const update = useUpdateEntryDetail(media.id, entry.id);
  const mobile = useIsMobile();
  const [draft, setDraft] = useState(String(entry.progress));
  const atEnd = total !== null && entry.progress >= total;
  const busy = update.isPending;

  function go(page: number, extra: { status?: "completed" } = {}) {
    if (!Number.isFinite(page)) return;
    const clamped = clampPage(page, total);
    setDraft(String(clamped));
    update.mutate({ progress: clamped, ...extra });
  }

  return (
    <div data-testid="page-progress-control" className="space-y-3">
      <div className="space-y-1">
        <p className="text-sm font-medium" data-testid="page-position">
          {formatPage(entry.progress, total)}
        </p>
        <ProgressMeter
          now={entry.progress}
          max={total && total > 0 ? total : null}
          label={`Page progress for ${media.title}`}
        />
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <label className="block text-sm">
          Current page
          <input
            type="number"
            inputMode="numeric"
            min={0}
            max={total ?? undefined}
            className={`${field} mt-1 block min-h-11`}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                go(draft.trim() === "" ? NaN : Number(draft));
              }
            }}
          />
        </label>
        <button
          type="button"
          className={btn}
          disabled={busy}
          onClick={() => go(draft.trim() === "" ? NaN : Number(draft))}
        >
          Set page
        </button>
        <button type="button" className={btn} disabled={busy || atEnd} onClick={() => go(entry.progress + 1)}>
          +1
        </button>
        <button type="button" className={btn} disabled={busy || atEnd} onClick={() => go(entry.progress + 10)}>
          +10
        </button>
        <button
          type="button"
          className={primary}
          disabled={busy || entry.status === "completed"}
          onClick={() => go(total ?? entry.progress, { status: "completed" })}
        >
          Mark finished
        </button>
      </div>
      {total !== null && !mobile && <p className="text-xs text-slate-500">Out of {total} pages.</p>}
      {update.isError && <ErrorMessage error={update.error} />}
    </div>
  );
}
