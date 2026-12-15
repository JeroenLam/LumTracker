import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { mediaTypesOfModule } from "@/modules/registry";
import { useCurrentModule } from "@/modules/useCurrentModule";
import { MediaTypeTabs } from "@/features/search/MediaTypeTabs";
import { useCalendar } from "./api";
import { NewFeed } from "./NewFeed";
import { WeekView } from "./WeekView";
import { addDays, browserTimeZone, dayKey, groupByDay, requestRange, resolveWeek, weekLabel } from "./week";

const btn =
  "rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800";

interface Props {
  /** IANA zone used to assign releases to days; defaults to the browser's. */
  timeZone?: string;
  now?: () => Date;
}

export function CalendarView({ timeZone = browserTimeZone(), now = () => new Date() }: Props) {
  const [sp, setSp] = useSearchParams();
  const current = now();
  const today = dayKey(current, timeZone);
  const start = resolveWeek(sp.get("week"), today);
  const typeParam = sp.get("type");
  const module = useCurrentModule();
  const type = mediaTypesOfModule(module.id).some((t) => t.id === typeParam) ? typeParam : null;

  const calendar = useCalendar(requestRange(start));

  const update = (week: string | null, nextType: string | null) => {
    const next = new URLSearchParams(sp);
    if (week && week !== resolveWeek(null, today)) next.set("week", week);
    else next.delete("week");
    if (nextType) next.set("type", nextType);
    else next.delete("type");
    setSp(next);
  };

  const groups = useMemo(() => {
    const items = (calendar.data?.items ?? []).filter((i) => !type || i.media.media_type === type);
    return groupByDay(items, start, timeZone);
  }, [calendar.data, start, timeZone, type]);
  const empty = groups.every((g) => g.items.length === 0);

  return (
    <div className="mt-4 space-y-4">
      <NewFeed now={now} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button type="button" className={btn} onClick={() => update(addDays(start, -7), type)}>
            Previous week
          </button>
          <button type="button" className={btn} onClick={() => update(null, type)}>
            Today
          </button>
          <button type="button" className={btn} onClick={() => update(addDays(start, 7), type)}>
            Next week
          </button>
          <h2 className="ml-2 font-semibold" aria-live="polite">
            {weekLabel(start)}
          </h2>
        </div>
        <MediaTypeTabs value={type} onChange={(t) => update(start, t)} />
      </div>
      <p className="text-xs text-slate-500">Times shown in {timeZone}.</p>
      {calendar.isPending && <Spinner label="Loading calendar" />}
      {calendar.isError && <ErrorMessage error={calendar.error} />}
      {calendar.data && empty && <p className="text-sm text-slate-500">No releases this week.</p>}
      {calendar.data && !empty && <WeekView groups={groups} timeZone={timeZone} today={today} now={current} />}
    </div>
  );
}
