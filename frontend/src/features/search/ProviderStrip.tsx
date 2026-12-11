import type { SearchResponse } from "./api";

const LABEL = { ok: "ok", failed: "failed", timed_out: "timed out" } as const;

type Provider = SearchResponse["providers"][number];

/** "ok (13)", "failed - <reason>" or just the reason when it already starts with the label. */
function describe(p: Provider): string {
  if (p.status === "ok") return `ok (${p.count})`;
  const label = LABEL[p.status];
  if (!p.error) return label;
  return p.error.toLowerCase().startsWith(label) ? p.error : `${label} - ${p.error}`;
}

/** Per-provider outcome, so a degraded search is visible instead of silently incomplete. */
export function ProviderStrip({ providers }: { providers: SearchResponse["providers"] }) {
  if (providers.length === 0) return null;
  const degraded = providers.some((p) => p.status !== "ok");
  return (
    <div aria-label="Provider status" role="group" className="text-sm">
      {degraded && (
        <p role="status" className="mb-2 text-amber-700 dark:text-amber-400">
          Some sources did not respond, so results may be incomplete.
        </p>
      )}
      <ul className="flex flex-wrap gap-2">
        {providers.map((p) => (
          <li
            key={p.provider}
            title={p.error ?? undefined}
            className={`rounded-md border px-2 py-1 ${
              p.status === "ok"
                ? "border-slate-200 text-slate-600 dark:border-slate-700 dark:text-slate-300"
                : "border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-200"
            }`}
          >
            <span className="font-medium">{p.display_name}</span>: {describe(p)}
          </li>
        ))}
      </ul>
    </div>
  );
}
