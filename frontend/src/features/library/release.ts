import type { Entry } from "./api";

type NextRelease = NonNullable<Entry["media"]["next_release"]>;

const HOUR = 3_600_000;
const DAY = 24 * HOUR;

/** "S02E05" for a seasoned show, "Ch. 112" for manga, "Ep. 5" otherwise; "" for a film. */
export function unitLabel(
  next: Pick<NextRelease, "season_number" | "unit_number">,
  mediaTypeId: string,
): string {
  if (mediaTypeId === "movie") return "";
  const n = Math.trunc(next.unit_number);
  if (mediaTypeId === "manga") return `Ch. ${n}`;
  if (next.season_number > 0)
    return `S${String(next.season_number).padStart(2, "0")}E${String(n).padStart(2, "0")}`;
  return `Ep. ${n}`;
}

function startOfDay(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

/**
 * How far away `at` is, as short text in the local time zone: "in 25m", "in 3h", "tomorrow",
 * "in 2d 4h" (under three days), "Fri 20:00" (under a week), then "Jan 14". Computed from `now`
 * once; callers do not tick, so the text refreshes when the page is rendered again.
 */
export function formatRelativeRelease(
  at: Date,
  now: Date,
  locale?: string,
): string {
  const diff = at.getTime() - now.getTime();
  if (diff <= 0) return "now";
  if (diff < HOUR) return `in ${Math.max(1, Math.floor(diff / 60_000))}m`;
  if (diff < DAY) return `in ${Math.floor(diff / HOUR)}h`;
  const dayGap = Math.round((startOfDay(at) - startOfDay(now)) / DAY);
  if (dayGap === 1) return "tomorrow";
  if (diff < 3 * DAY) {
    const days = Math.floor(diff / DAY);
    const hours = Math.floor((diff % DAY) / HOUR);
    return hours > 0 ? `in ${days}d ${hours}h` : `in ${days}d`;
  }
  if (diff < 7 * DAY) {
    const weekday = at.toLocaleDateString(locale, { weekday: "short" });
    const time = at.toLocaleTimeString(locale, {
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
    return `${weekday} ${time}`;
  }
  const sameYear = at.getFullYear() === now.getFullYear();
  return at.toLocaleDateString(locale, {
    month: "short",
    day: "numeric",
    ...(sameYear ? {} : { year: "numeric" }),
  });
}

/** The exact local date and time, for titles and screen readers. */
export function formatExactRelease(at: Date, locale?: string): string {
  return at.toLocaleString(locale, { dateStyle: "full", timeStyle: "short" });
}

export interface NextBadge {
  text: string;
  /** Full text with the exact date, for `title`. */
  detail: string;
  /** The exact local date and time, read out after the text by screen readers. */
  exact: string;
}

/** The "Next: S02E05 in 2d 4h" badge of an entry, or null when it should not show one. */
export function nextBadge(
  entry: Entry,
  now: Date = new Date(),
  locale?: string,
): NextBadge | null {
  const next = entry.media.next_release;
  if (!next || entry.status === "completed" || entry.status === "dropped")
    return null;
  const at = new Date(next.released_at);
  if (Number.isNaN(at.getTime())) return null;
  const unit = unitLabel(next, entry.media.media_type);
  const when = formatRelativeRelease(at, now, locale);
  const label = [unit, when].filter(Boolean).join(" ");
  const exact = formatExactRelease(at, locale);
  return {
    text: `Next: ${label}`,
    detail: `Next release${unit ? `: ${unit}` : ""}, ${exact}`,
    exact,
  };
}

/** Entries whose owners care how far they are behind (not planned or dropped ones). */
const BEHIND_STATUSES = new Set([
  "current",
  "repeating",
  "paused",
  "completed",
]);

/** Units the user is behind on, or 0 when not applicable. */
export function behindCount(entry: Pick<Entry, "behind" | "status">): number {
  return BEHIND_STATUSES.has(entry.status) ? (entry.behind ?? 0) : 0;
}

/** "caught up" shows only for a show that is still airing and being followed. */
export function isCaughtUp(entry: Entry): boolean {
  return (
    entry.media.airing === true &&
    entry.behind === 0 &&
    (entry.status === "current" || entry.status === "repeating")
  );
}

/** Whether an entry can ever show a release badge (reserves the badge line). */
export function hasReleaseBadges(entry: Entry): boolean {
  return (
    behindCount(entry) > 0 ||
    isCaughtUp(entry) ||
    entry.media.next_release != null
  );
}
