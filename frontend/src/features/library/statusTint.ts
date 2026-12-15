import type { LibraryStatus } from "./statuses";

/**
 * Colour classes of a library card (background and border) for an entry status, so the status
 * shows at a glance in the grid, the list and the mobile layout. Low-alpha tints keep the
 * text contrast (checked against WCAG AA); the status stays readable as text in the card, so
 * colour is only a hint. *Current* (and *repeating*) is the plain card; *planning* is a touch
 * lighter, *completed* green, *paused* orange and *dropped* red.
 */
const PLAIN =
  "border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900";

/** Secondary text inside tinted cards is darkened (light) or lightened (dark) to stay AA. */
const TEXT =
  "[&_.text-slate-500]:text-slate-600 dark:[&_.text-slate-500]:text-slate-400";

const TINTS: Record<LibraryStatus, string> = {
  current: PLAIN,
  repeating: PLAIN,
  planning: `border-slate-200/70 bg-white/50 dark:border-slate-700 dark:bg-slate-800/70 ${TEXT}`,
  completed: `border-emerald-300 bg-emerald-500/10 dark:border-emerald-800 dark:bg-emerald-500/10 ${TEXT}`,
  paused: `border-orange-300 bg-orange-500/10 dark:border-orange-800 dark:bg-orange-500/10 ${TEXT}`,
  dropped: `border-rose-300 bg-rose-500/10 dark:border-rose-800 dark:bg-rose-500/10 ${TEXT}`,
};

/** Tailwind classes for the card of an entry with this status (unknown statuses stay plain). */
export function statusTint(status: string): string {
  return TINTS[status as LibraryStatus] ?? PLAIN;
}
