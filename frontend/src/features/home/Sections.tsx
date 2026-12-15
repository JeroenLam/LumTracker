import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { mediaType } from "@/config/mediaTypes";
import type { Entry } from "@/features/library/api";
import { entryMeta } from "@/features/library/meta";
import { writeLastVisit } from "@/features/calendar/lastVisit";
import { browserTimeZone, formatDay, dayKey, formatTime } from "@/features/calendar/week";
import type { Home } from "./api";
import { useModulePath } from "@/modules/useCurrentModule";

const card = "rounded-lg border border-slate-200 p-4 dark:border-slate-800";

export function Section({ id, title, action, children }: { id: string; title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <h2 id={id} className="text-lg font-semibold">
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-lg border border-dashed border-slate-300 p-4 text-sm text-slate-500 dark:border-slate-700 dark:text-slate-400">{children}</p>;
}

type Feed = Home["new_since"];

function describeGroup(g: Feed["groups"][number]): string {
  const type = mediaType(g.media.media_type);
  if (type.single) return "New release";
  const noun = g.count === 1 ? type.unit.singular : type.unit.plural;
  const range = g.first_number === g.last_number ? `${g.first_number}` : `${g.first_number}–${g.last_number}`;
  return `${g.count} new ${noun} (${range})`;
}

/** New episodes/chapters announced since the "last visit" marker shared with the calendar. */
export function NewSince({ feed, now }: { feed: Feed; now: () => Date }) {
  const mp = useModulePath();
  const [seen, setSeen] = useState(false);
  const groups = seen ? [] : feed.groups;
  const markSeen = () => {
    writeLastVisit(feed.latest ?? now().toISOString());
    setSeen(true);
  };
  return (
    <Section
      id="home-new"
      title="New since your last visit"
      action={
        <button
          type="button"
          onClick={markSeen}
          disabled={groups.length === 0}
          className="rounded-md border border-slate-300 px-3 py-1 text-sm hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          Mark all seen
        </button>
      }
    >
      {groups.length === 0 ? (
        <Empty>{seen ? "All caught up." : "Nothing new since your last visit."}</Empty>
      ) : (
        <ul className={`${card} divide-y divide-slate-200 dark:divide-slate-800`}>
          {groups.map((g) => (
            <li key={`${g.media.id}-${g.kind}`} className="flex items-baseline justify-between gap-3 py-2 first:pt-0 last:pb-0">
              <Link to={mp(`/media/${g.media.id}`)} className="min-w-0 truncate font-medium hover:underline">
                {g.media.title}
              </Link>
              <span className="shrink-0 text-sm text-slate-600 dark:text-slate-400">{describeGroup(g)}</span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function releaseLabel(i: Home["upcoming"][number]): string {
  const type = mediaType(i.media.media_type);
  if (type.single) return i.title ?? "Release";
  const unit = type.unit.singular.charAt(0).toUpperCase() + type.unit.singular.slice(1);
  const season = i.season_number > 0 ? `S${i.season_number} ` : "";
  return `${season}${unit} ${i.number}${i.title ? `: ${i.title}` : ""}`;
}

/** Releases of everything in the library but dropped entries, in the next seven days. */
export function ComingUp({ items, timeZone = browserTimeZone() }: { items: Home["upcoming"]; timeZone?: string }) {
  const mp = useModulePath();
  return (
    <Section id="home-upcoming" title="Coming up this week" action={<Link to={mp("/calendar")} className="text-sm text-brand-600 underline dark:text-brand-500">Calendar</Link>}>
      {items.length === 0 ? (
        <Empty>Nothing from your library is due in the next seven days.</Empty>
      ) : (
        <ul className={`${card} divide-y divide-slate-200 dark:divide-slate-800`}>
          {items.map((i) => (
            <li key={i.unit_id} className="flex items-baseline justify-between gap-3 py-2 first:pt-0 last:pb-0">
              <div className="min-w-0">
                <Link to={mp(`/media/${i.media.id}`)} className="font-medium hover:underline">
                  {i.media.title}
                </Link>
                <p className="truncate text-sm text-slate-600 dark:text-slate-400">{releaseLabel(i)}</p>
              </div>
              <time dateTime={i.released_at} className="shrink-0 text-sm text-slate-500">
                {formatDay(dayKey(i.released_at, timeZone), { weekday: "short", day: "numeric", month: "short" })}, {formatTime(i.released_at, timeZone)}
              </time>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Poster({ entry }: { entry: Entry }) {
  const [failed, setFailed] = useState(false);
  const url = entry.media.cover_url;
  const box = "aspect-[2/3] w-full rounded";
  return !url || failed ? (
    <div aria-hidden="true" className={`${box} flex items-center justify-center bg-slate-200 text-3xl font-semibold text-slate-400 dark:bg-slate-800 dark:text-slate-600`}>
      {entry.media.title.charAt(0).toUpperCase()}
    </div>
  ) : (
    <img src={url} alt="" loading="lazy" onError={() => setFailed(true)} className={`${box} object-cover`} />
  );
}

/** A few planned entries to pick from. */
export function Planned({ entries }: { entries: Entry[] }) {
  const mp = useModulePath();
  return (
    <Section id="home-planned" title="Up next from your planned list" action={<Link to={mp("/library?status=planning")} className="text-sm text-brand-600 underline dark:text-brand-500">All planned</Link>}>
      {entries.length === 0 ? (
        <Empty>
          Nothing planned yet. <Link to={mp("/search")} className="text-brand-600 underline dark:text-brand-500">Search</Link> for something and add it as planning.
        </Empty>
      ) : (
        <ul className="grid grid-cols-3 gap-3 sm:grid-cols-4 lg:grid-cols-6">
          {entries.map((e) => (
            <li key={e.id}>
              <Link to={mp(`/media/${e.media.id}`)} className="group block space-y-1 focus-visible:outline-brand-600">
                <Poster entry={e} />
                <span className="line-clamp-2 text-sm font-medium group-hover:underline">{e.media.title}</span>
                <span className="block text-xs text-slate-500">{entryMeta(e)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}
