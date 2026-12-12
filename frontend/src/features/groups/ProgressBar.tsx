/** Aggregate progress of a group: consumed units over known units. */
export function GroupProgress({
  done,
  total,
  unknown = 0,
  label,
}: {
  done: number;
  total: number;
  unknown?: number;
  label: string;
}) {
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
  return (
    <div className="space-y-1">
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={done}
        className="h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
      >
        <div
          className="h-full rounded-full bg-brand-600"
          style={{ width: `${pct}%` }}
        />
      </div>
      <p className="text-xs text-slate-500">
        {total > 0 ? `${done} / ${total} units` : "No unit counts yet"}
        {unknown > 0 && ` · ${unknown} without a known total`}
      </p>
    </div>
  );
}
