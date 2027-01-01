import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { entryMeta } from "@/features/library/meta";
import { initialSince } from "@/features/calendar/lastVisit";
import { useModulePath } from "@/modules/useCurrentModule";
import { useContinueStep, useHome } from "./api";
import { ContinueCard } from "./ContinueCard";
import { groupByType, READ_TYPE_ORDER } from "./groupByType";
import { Empty, Section } from "./Sections";

const card = "rounded-lg border border-slate-200 dark:border-slate-800";

/** Recently finished books and manga: the last few completed entries of the Read module. */
function useFinished() {
  return useQuery({
    queryKey: ["library", "read-finished"],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/library", {
          params: {
            query: { module: "read", status: "completed", sort: "updated", descending: true, limit: 6 },
          },
        }),
      ),
  });
}

/**
 * The Read home: what you are reading (page or chapter progress with a one-tap +1), your
 * "Want to read" list and what you finished lately. Only Read's media types are counted.
 */
export function ReadHomeView({ now = () => new Date() }: { now?: () => Date }) {
  const mp = useModulePath();
  const [since] = useState(() => initialSince(now()));
  const home = useHome(since);
  const finished = useFinished();
  const { step, pendingId, error } = useContinueStep();

  if (home.isPending) return <Spinner label="Loading your reading" />;
  if (home.isError) return <ErrorMessage error={home.error} className="mt-4" />;
  const data = home.data;

  if (data.entry_count === 0) {
    return (
      <div className="mt-6 rounded-lg border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
        <h2 className="text-lg font-semibold">Nothing to read yet</h2>
        <p className="mt-2 text-slate-600 dark:text-slate-400">
          Add a book or a manga you are reading and it will show up here.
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
      <Section
        id="read-reading"
        title="Reading now"
        action={
          <Link to={mp("/library?status=current")} className="text-sm text-brand-600 underline dark:text-brand-500">
            All in progress
          </Link>
        }
      >
        {error && <ErrorMessage error={error} />}
        {data.continue.length === 0 ? (
          <Empty>
            Nothing in progress. <Link to={mp("/library?status=planning")} className="text-brand-600 underline dark:text-brand-500">Start one from your list</Link>.
          </Empty>
        ) : (
          <div className="space-y-5">
            {groupByType(data.continue, READ_TYPE_ORDER).map(({ type, items }) => (
              <section key={type.id} aria-labelledby={`read-reading-${type.id}`} className="space-y-2">
                <h3 id={`read-reading-${type.id}`} className="text-sm font-semibold text-slate-600 dark:text-slate-400">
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

      <Section
        id="read-want"
        title="Want to read"
        action={
          <Link to={mp("/library?status=planning")} className="text-sm text-brand-600 underline dark:text-brand-500">
            All planned
          </Link>
        }
      >
        {data.planned.length === 0 ? (
          <Empty>
            Nothing planned. <Link to={mp("/search")} className="text-brand-600 underline dark:text-brand-500">Search</Link> for a book and add it as planning.
          </Empty>
        ) : (
          <ul className={`${card} divide-y divide-slate-200 dark:divide-slate-800`}>
            {data.planned.slice(0, 6).map((e) => (
              <li key={e.id} className="flex items-baseline justify-between gap-3 px-4 py-2.5">
                <Link to={mp(`/media/${e.media.id}`)} className="min-w-0 truncate font-medium hover:underline">
                  {e.media.title}
                </Link>
                <span className="shrink-0 text-sm text-slate-500 dark:text-slate-400">{entryMeta(e)}</span>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section id="read-finished" title="Recently finished">
        {finished.isPending ? (
          <Spinner label="Loading finished titles" />
        ) : finished.isError ? (
          <ErrorMessage error={finished.error} />
        ) : finished.data.items.length === 0 ? (
          <Empty>Nothing finished yet.</Empty>
        ) : (
          <ul className={`${card} divide-y divide-slate-200 dark:divide-slate-800`}>
            {finished.data.items.map((e) => (
              <li key={e.id} className="flex items-baseline justify-between gap-3 px-4 py-2.5">
                <Link to={mp(`/media/${e.media.id}`)} className="min-w-0 truncate font-medium hover:underline">
                  {e.media.title}
                </Link>
                <span className="shrink-0 text-sm text-slate-500 dark:text-slate-400">
                  {e.score !== null ? `Score ${e.score}` : entryMeta(e)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}
