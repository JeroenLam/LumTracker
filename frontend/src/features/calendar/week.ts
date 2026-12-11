import type { Schema } from "@/api/client";

export type CalendarItem = Schema["CalendarItem"];

const DAY_MS = 86_400_000;
const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

/** The browser's IANA time zone. Everything below takes the zone as a parameter for testing. */
export function browserTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

/** `YYYY-MM-DD` of an instant as seen in `timeZone`. */
export function dayKey(instant: Date | string, timeZone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date(instant));
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

function fromKey(key: string): Date {
  return new Date(`${key}T00:00:00Z`);
}

/** Add whole days to a civil date key (zone independent). */
export function addDays(key: string, days: number): string {
  return new Date(fromKey(key).getTime() + days * DAY_MS).toISOString().slice(0, 10);
}

/** Monday of the week containing the civil date. */
export function weekStart(key: string): string {
  const dow = (fromKey(key).getUTCDay() + 6) % 7; // Monday = 0
  return addDays(key, -dow);
}

/** Parse a `?week=` value to a Monday, falling back to this week. */
export function resolveWeek(param: string | null, today: string): string {
  if (param && ISO_DAY.test(param) && !Number.isNaN(fromKey(param).getTime())) {
    return weekStart(param);
  }
  return weekStart(today);
}

export function weekDays(start: string): string[] {
  return Array.from({ length: 7 }, (_, i) => addDays(start, i));
}

/**
 * Release times are UTC and a local day can start on the previous or end on the next UTC
 * date, so the request is padded by one day on each side and regrouped locally.
 */
export function requestRange(start: string): { start: string; end: string } {
  return { start: addDays(start, -1), end: addDays(start, 7) };
}

export interface DayGroup {
  day: string;
  items: CalendarItem[];
}

/** Group releases by local day for the seven days of the week, each day sorted by time. */
export function groupByDay(items: CalendarItem[], start: string, timeZone: string): DayGroup[] {
  const days = weekDays(start);
  const buckets = new Map<string, CalendarItem[]>(days.map((d) => [d, []]));
  for (const item of items) buckets.get(dayKey(item.released_at, timeZone))?.push(item);
  return days.map((day) => ({
    day,
    items: (buckets.get(day) ?? []).sort(
      (a, b) => a.released_at.localeCompare(b.released_at) || a.media.title.localeCompare(b.media.title),
    ),
  }));
}

export function formatDay(key: string, options: Intl.DateTimeFormatOptions): string {
  return new Intl.DateTimeFormat(undefined, { ...options, timeZone: "UTC" }).format(fromKey(key));
}

export function formatTime(instant: string, timeZone: string): string {
  return new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", timeZone }).format(
    new Date(instant),
  );
}

export function weekLabel(start: string): string {
  const end = addDays(start, 6);
  const fmt: Intl.DateTimeFormatOptions = { day: "numeric", month: "short" };
  return `${formatDay(start, fmt)} – ${formatDay(end, { ...fmt, year: "numeric" })}`;
}
