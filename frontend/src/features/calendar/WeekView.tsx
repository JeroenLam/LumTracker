import { Link } from "react-router-dom";
import { mediaType } from "@/config/mediaTypes";
import { formatDay, formatTime, type CalendarItem, type DayGroup } from "./week";
import { useModulePath } from "@/modules/useCurrentModule";

function unitLabel(item: CalendarItem): string {
  const type = mediaType(item.media.media_type);
  const unit = type.unit.singular;
  const label = `${unit.charAt(0).toUpperCase()}${unit.slice(1)}`;
  const season = item.season_number > 0 ? `S${item.season_number} ` : "";
  const name = type.single ? label : `${season}${label} ${item.number}`;
  return item.title ? `${name}: ${item.title}` : name;
}

function Release({ item, timeZone, upcoming }: { item: CalendarItem; timeZone: string; upcoming: boolean }) {
  const mp = useModulePath();
  return (
    <li
      data-state={item.consumed ? "consumed" : upcoming ? "upcoming" : "aired"}
      className="rounded-md border border-slate-200 p-2 text-sm dark:border-slate-800"
    >
      <Link to={mp(`/media/${item.media.id}`)} className="font-medium hover:underline">
        {item.media.title}
      </Link>
      <div className="text-slate-600 dark:text-slate-400">{unitLabel(item)}</div>
      <div className="mt-1 flex items-center gap-2 text-xs text-slate-500">
        <time dateTime={item.released_at}>{formatTime(item.released_at, timeZone)}</time>
        <span
          className={`rounded px-1.5 py-0.5 font-medium ${
            item.consumed
              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/60 dark:text-emerald-200"
              : upcoming
                ? "bg-sky-100 text-sky-800 dark:bg-sky-900/60 dark:text-sky-200"
                : "bg-amber-100 text-amber-800 dark:bg-amber-900/60 dark:text-amber-200"
          }`}
        >
          {item.consumed ? "Consumed" : upcoming ? "Upcoming" : "Aired"}
        </span>
      </div>
    </li>
  );
}

/**
 * Mobile: a vertical agenda (days with releases only). Desktop: seven columns. One markup,
 * so both layouts share the same accessible structure.
 */
export function WeekView({
  groups,
  timeZone,
  today,
  now,
}: {
  groups: DayGroup[];
  timeZone: string;
  today: string;
  now: Date;
}) {
  return (
    <ol className="grid gap-3 lg:grid-cols-7" aria-label="Week">
      {groups.map(({ day, items }) => (
        <li
          key={day}
          data-day={day}
          className={`${items.length === 0 ? "hidden lg:block" : ""} rounded-lg border p-2 ${
            day === today ? "border-brand-500" : "border-slate-200 dark:border-slate-800"
          }`}
        >
          <h3 className="mb-2 text-sm font-semibold">
            {formatDay(day, { weekday: "short", day: "numeric", month: "short" })}
            {day === today && <span className="ml-2 text-xs text-brand-600">Today</span>}
          </h3>
          {items.length === 0 ? (
            <p className="text-xs text-slate-400">No releases</p>
          ) : (
            <ul className="space-y-2">
              {items.map((item) => (
                <Release
                  key={item.unit_id}
                  item={item}
                  timeZone={timeZone}
                  upcoming={new Date(item.released_at) > now}
                />
              ))}
            </ul>
          )}
        </li>
      ))}
    </ol>
  );
}
