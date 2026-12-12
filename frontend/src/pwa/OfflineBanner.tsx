import { useOfflineSync } from "./useOfflineSync";

/** Status strip under the header: offline mode, pending queue, and rejected changes. */
export function OfflineBanner() {
  const { online, pending, notices, dismiss } = useOfflineSync();
  const queued = pending
    ? ` ${pending} change${pending === 1 ? "" : "s"} queued.`
    : "";
  return (
    <div className="space-y-px">
      {!online && (
        <p
          role="status"
          className="bg-amber-100 px-4 py-2 text-center text-sm text-amber-900 dark:bg-amber-900/40 dark:text-amber-100"
        >
          You are offline. Showing your last loaded library, read-only; +1
          changes are queued and sync when you are back online.
          {queued}
        </p>
      )}
      {online && pending > 0 && (
        <p
          role="status"
          className="bg-brand-50 px-4 py-2 text-center text-sm text-brand-700 dark:bg-slate-800 dark:text-slate-100"
        >
          Syncing {pending} queued change{pending === 1 ? "" : "s"}…
        </p>
      )}
      {notices.map((message, i) => (
        <p
          key={i}
          role="alert"
          className="flex items-center justify-center gap-3 bg-red-100 px-4 py-2 text-sm text-red-800 dark:bg-red-950 dark:text-red-200"
        >
          <span>{message}</span>
          <button
            type="button"
            onClick={() => dismiss(i)}
            className="underline"
          >
            Dismiss
          </button>
        </p>
      ))}
    </div>
  );
}
