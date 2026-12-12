import type { Entry } from "./api";
import { progressValue } from "./progress";

/** Thin progress bar with a fixed height (no layout shift); striped and value-less when the total is unknown. */
export function ProgressBar({ entry }: { entry: Entry }) {
  const { now, max } = progressValue(entry);
  const label = `Progress for ${entry.media.title}`;
  const done = max !== null && now >= max;
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={max ?? undefined}
      aria-valuenow={max === null ? undefined : now}
      aria-valuetext={max === null ? "Total unknown" : undefined}
      className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"
    >
      {max === null ? (
        <div className="h-full w-full bg-[repeating-linear-gradient(45deg,transparent_0_4px,rgb(148_163_184/0.5)_4px_8px)]" />
      ) : (
        <div
          data-testid="progress-fill"
          className={`h-full rounded-full ${done ? "bg-emerald-500" : "bg-brand-600"}`}
          style={{ width: `${(now / max) * 100}%` }}
        />
      )}
    </div>
  );
}
