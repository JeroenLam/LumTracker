// Class names shared by the Games screens. Controls are at least 2.75rem (min-h-11) tall so they
// are comfortable to hit on a phone; the same sizes are used on the desktop layout.
export const field =
  "min-h-11 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-base dark:border-slate-700 dark:bg-slate-900";
const btn =
  "inline-flex min-h-11 items-center justify-center rounded-md px-4 py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 disabled:opacity-50";
export const primary = `${btn} bg-brand-600 text-white hover:bg-brand-700`;
export const secondary = `${btn} border border-slate-300 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800`;
export const danger = `${btn} border border-red-300 text-red-700 hover:bg-red-50 dark:border-red-900 dark:text-red-400 dark:hover:bg-red-950`;
export const card =
  "rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900";
export const hint = "text-sm text-slate-600 dark:text-slate-400";
