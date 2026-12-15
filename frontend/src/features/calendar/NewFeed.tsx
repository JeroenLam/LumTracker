import { useState } from "react";
import { Link } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { mediaType } from "@/config/mediaTypes";
import { useNewFeed, type FeedGroup } from "./api";
import { initialSince, writeLastVisit } from "./lastVisit";
import { useModulePath } from "@/modules/useCurrentModule";

function describeGroup(g: FeedGroup): string {
  const type = mediaType(g.media.media_type);
  if (type.single) return "New release";
  const unit = type.unit;
  const noun = g.count === 1 ? unit.singular : unit.plural;
  const range = g.first_number === g.last_number ? `${g.first_number}` : `${g.first_number}–${g.last_number}`;
  return `${g.count} new ${noun} (${range})`;
}

/** "New since last visit": new episodes/chapters announced since the stored marker. */
export function NewFeed({ now = () => new Date() }: { now?: () => Date }) {
  const mp = useModulePath();
  const [since] = useState(() => initialSince(now()));
  const [seen, setSeen] = useState(false);
  const feed = useNewFeed(since);

  const markSeen = () => {
    writeLastVisit(feed.data?.latest ?? now().toISOString());
    setSeen(true);
  };
  const groups = seen ? [] : (feed.data?.groups ?? []);

  return (
    <section aria-labelledby="new-feed-title" className="rounded-lg border border-slate-200 p-4 dark:border-slate-800">
      <div className="flex items-center justify-between gap-3">
        <h2 id="new-feed-title" className="text-lg font-semibold">
          New since last visit
        </h2>
        <button
          type="button"
          onClick={markSeen}
          disabled={!feed.data || groups.length === 0}
          className="rounded-md border border-slate-300 px-3 py-1 text-sm hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          Mark all seen
        </button>
      </div>
      {feed.isPending && <Spinner label="Loading new releases" />}
      {feed.isError && <ErrorMessage error={feed.error} className="mt-2" />}
      {feed.data && groups.length === 0 && (
        <p className="mt-2 text-sm text-slate-500">{seen ? "All caught up." : "Nothing new."}</p>
      )}
      {groups.length > 0 && (
        <ul className="mt-3 divide-y divide-slate-200 dark:divide-slate-800">
          {groups.map((g) => (
            <li key={`${g.media.id}-${g.kind}`} className="flex items-baseline justify-between gap-3 py-2">
              <Link to={mp(`/media/${g.media.id}`)} className="font-medium hover:underline">
                {g.media.title}
              </Link>
              <span className="text-sm text-slate-600 dark:text-slate-400">{describeGroup(g)}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
