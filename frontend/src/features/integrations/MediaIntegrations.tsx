import type { MediaIntegration } from "./api";
import { useMediaIntegrations } from "./api";
import { safeUrl, summariseUnits } from "./mediaInfo";

const STATUS_STYLE: Record<string, string> = {
  available: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
  partial: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300",
  downloading: "bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-300",
  monitored: "bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300",
  missing: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300",
};
const NEUTRAL = "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";

function Entry({ item }: { item: MediaIntegration }) {
  const title = `${item.integration_name} · ${item.instance_name}`;
  if (item.error) {
    return (
      <li className="rounded-md border border-slate-200 p-3 text-sm dark:border-slate-800">
        <span className="font-medium">{title}</span>
        <p role="alert" className="mt-1 text-red-600 dark:text-red-400">
          Could not reach it: {item.error}
        </p>
      </li>
    );
  }
  const links = item.links.flatMap((l) => {
    const href = safeUrl(l.url);
    return href ? [{ label: l.label, href }] : [];
  });
  return (
    <li className="space-y-2 rounded-md border border-slate-200 p-3 text-sm dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{title}</span>
        {item.status && (
          <span
            className={`rounded px-1.5 py-0.5 text-xs ${STATUS_STYLE[item.status] ?? NEUTRAL}`}
          >
            {item.status}
          </span>
        )}
      </div>
      {item.summary && <p className="text-slate-600 dark:text-slate-400">{item.summary}</p>}
      {item.units.length > 0 && (
        <p className="text-slate-600 dark:text-slate-400">{summariseUnits(item.units)}</p>
      )}
      {links.length > 0 && (
        <div className="flex flex-wrap gap-3">
          {links.map((l) => (
            <a
              key={l.href}
              href={l.href}
              target="_blank"
              rel="noopener noreferrer"
              className="text-brand-600 underline dark:text-brand-500"
            >
              {l.label}
            </a>
          ))}
        </div>
      )}
    </li>
  );
}

/** Links and availability from connected services; renders nothing when there is none. */
export function MediaIntegrations({ mediaId }: { mediaId: number }) {
  const query = useMediaIntegrations(mediaId);
  if (!query.data || query.data.length === 0) return null;
  return (
    <section aria-labelledby="integrations-heading" className="space-y-2">
      <h2 id="integrations-heading" className="text-lg font-semibold">
        Connected services
      </h2>
      <ul className="space-y-2">
        {query.data.map((item) => (
          <Entry key={item.instance_id} item={item} />
        ))}
      </ul>
    </section>
  );
}
