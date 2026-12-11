import { useState } from "react";
import type { ImportReport, CommitOptions } from "./api";
import { CONFLICT_OPTIONS } from "./sources";

/** Step 3: how to treat entries that are already in the library. */
export function OptionsStep({
  report,
  busy,
  onBack,
  onStart,
}: {
  report: ImportReport;
  busy: boolean;
  onBack: () => void;
  onStart: (options: CommitOptions) => void;
}) {
  const [policy, setPolicy] = useState<CommitOptions["on_conflict"]>("skip");
  const [skipUnmatched, setSkipUnmatched] = useState(true);
  const existing = report.conflicts.length + report.unchanged;
  return (
    <div className="space-y-4">
      <fieldset>
        <legend className="text-sm font-medium">
          {existing > 0
            ? `${existing} entries are already in your library. What should happen to them?`
            : "Entries already in your library"}
        </legend>
        <div className="mt-2 space-y-2">
          {CONFLICT_OPTIONS.map((o) => (
            <label key={o.id} className="flex items-start gap-2 text-sm">
              <input
                type="radio"
                name="on_conflict"
                value={o.id}
                checked={policy === o.id}
                onChange={() => setPolicy(o.id)}
                className="mt-1"
              />
              <span>
                {o.label}
                <span className="block text-xs text-slate-500">{o.hint}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          checked={skipUnmatched}
          onChange={(e) => setSkipUnmatched(e.target.checked)}
          className="mt-1"
        />
        <span>
          Skip entries that cannot be matched
          <span className="block text-xs text-slate-500">
            When unchecked, the import is refused if any entry cannot be matched.
          </span>
        </span>
      </label>
      <div className="flex gap-2">
        <button
          type="button"
          onClick={onBack}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm dark:border-slate-700"
        >
          Back
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => onStart({ on_conflict: policy, skip_unmatched: skipUnmatched })}
          className="rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500"
        >
          {busy ? "Starting..." : "Start import"}
        </button>
      </div>
    </div>
  );
}
