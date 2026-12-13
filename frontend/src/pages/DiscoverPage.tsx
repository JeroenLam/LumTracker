import { useSearchParams } from "react-router-dom";
import { PageTitle } from "@/components/PageTitle";
import { BecausePicker } from "@/features/discover/BecausePicker";
import { DiscoverResults } from "@/features/discover/DiscoverResults";
import { MediaTypeTabs } from "@/features/search/MediaTypeTabs";

const TABS = [
  { id: "seasonal", label: "Seasonal" },
  { id: "trending", label: "Trending" },
  { id: "popular", label: "Popular" },
  { id: "because", label: "Because you liked" },
] as const;
type TabId = (typeof TABS)[number]["id"];

const tabClass = (active: boolean) =>
  `rounded-md px-3 py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-brand-500 ${
    active
      ? "bg-brand-600 text-white"
      : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
  }`;

/** Discovery: seasonal chart, trending, popular and recommendations. State lives in the URL. */
export function DiscoverPage() {
  const [params, setParams] = useSearchParams();
  const tab = (TABS.find((t) => t.id === params.get("tab"))?.id ?? "seasonal") as TabId;
  const type = params.get("type");
  const entry = Number(params.get("entry")) || null;

  const update = (change: Record<string, string | null>) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(change)) {
          if (v) next.set(k, v);
          else next.delete(k);
        }
        return next;
      },
      { replace: true },
    );

  return (
    <section className="flex flex-col gap-4">
      <PageTitle>Discover</PageTitle>
      <div role="tablist" aria-label="Discovery lists" className="flex flex-wrap gap-1">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => update({ tab: t.id === "seasonal" ? null : t.id })}
            className={tabClass(tab === t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-label={`${TABS.find((t) => t.id === tab)?.label} suggestions`} className="flex flex-col gap-4">
        {(tab === "trending" || tab === "popular") && (
          <MediaTypeTabs value={type} onChange={(v) => update({ type: v })} />
        )}
        {tab === "because" ? (
          <BecausePicker entryId={entry} onChange={(id) => update({ entry: id ? String(id) : null })} />
        ) : (
          <DiscoverResults
            key={tab}
            params={{ kind: tab, type: tab === "seasonal" ? null : type }}
            label={`${TABS.find((t) => t.id === tab)?.label} works`}
          />
        )}
      </div>
    </section>
  );
}
