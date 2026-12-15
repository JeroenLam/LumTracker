import { useState } from "react";
import { Link } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { initialSince } from "@/features/calendar/lastVisit";
import { mediaType, type MediaTypeConfig } from "@/config/mediaTypes";
import { useContinueStep, useHome, type ContinueItem } from "./api";
import { ContinueCard } from "./ContinueCard";
import { ComingUp, Empty, NewSince, Planned, Section } from "./Sections";
import { useModulePath } from "@/modules/useCurrentModule";

/** Order of the Continue sections; types not listed follow in the order they appear. */
const TYPE_ORDER = ["anime", "movie", "series", "manga", "book"];

/** Continue items split per media type (fixed order, empty types left out), keeping their order. */
function groupByType(items: ContinueItem[]): { type: MediaTypeConfig; items: ContinueItem[] }[] {
  const byType = new Map<string, ContinueItem[]>();
  for (const item of items) {
    const id = item.entry.media.media_type;
    byType.set(id, [...(byType.get(id) ?? []), item]);
  }
  const ids = [...TYPE_ORDER.filter((id) => byType.has(id)), ...[...byType.keys()].filter((id) => !TYPE_ORDER.includes(id))];
  return ids.map((id) => ({ type: mediaType(id), items: byType.get(id) ?? [] }));
}

/** The landing page: pick up where you left off, what is new, what is coming and what is planned. */
export function HomeView({ now = () => new Date(), timeZone }: { now?: () => Date; timeZone?: string }) {
  const mp = useModulePath();
  const [since] = useState(() => initialSince(now()));
  const home = useHome(since);
  const { step, pendingId, error } = useContinueStep();

  if (home.isPending) return <Spinner label="Loading your home page" />;
  if (home.isError) return <ErrorMessage error={home.error} className="mt-4" />;
  const data = home.data;

  if (data.entry_count === 0) {
    return (
      <div className="mt-6 rounded-lg border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
        <h2 className="text-lg font-semibold">Nothing here yet</h2>
        <p className="mt-2 text-slate-600 dark:text-slate-400">
          Your library is empty. Add something you are watching or reading and it will show up here.
        </p>
        <Link
          to={mp("/search")}
          className="mt-4 inline-block rounded-md bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700"
        >
          Add something
        </Link>
      </div>
    );
  }

  return (
    <div className="mt-4 space-y-8">
      <Section id="home-continue" title="Continue">
        {error && <ErrorMessage error={error} />}
        {data.continue.length === 0 ? (
          <Empty>
            You are all caught up. <Link to={mp("/library?status=planning")} className="text-brand-600 underline dark:text-brand-500">Pick something from your planned list</Link> or{" "}
            <Link to={mp("/search")} className="text-brand-600 underline dark:text-brand-500">add something new</Link>.
          </Empty>
        ) : (
          <div className="space-y-5">
            {groupByType(data.continue).map(({ type, items }) => (
              <section key={type.id} aria-labelledby={`home-continue-${type.id}`} className="space-y-2">
                <h3 id={`home-continue-${type.id}`} className="text-sm font-semibold text-slate-600 dark:text-slate-400">
                  {type.label} <span className="font-normal">({items.length})</span>
                </h3>
                <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                  {items.map((item) => (
                    <ContinueCard key={item.entry.id} item={item} onStep={step} busy={pendingId === item.entry.id} />
                  ))}
                </ul>
              </section>
            ))}
          </div>
        )}
      </Section>
      <NewSince feed={data.new_since} now={now} />
      <ComingUp items={data.upcoming} timeZone={timeZone} />
      <Planned entries={data.planned} />
    </div>
  );
}
