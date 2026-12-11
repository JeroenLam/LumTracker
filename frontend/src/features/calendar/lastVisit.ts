export const LAST_VISIT_KEY = "lumtracker.lastVisit";
/** First visit (nothing stored): only look this far back so the feed is not noisy. */
export const FIRST_VISIT_DAYS = 7;

export function readLastVisit(): string | null {
  try {
    const v = window.localStorage.getItem(LAST_VISIT_KEY);
    return v && !Number.isNaN(Date.parse(v)) ? v : null;
  } catch {
    return null;
  }
}

export function writeLastVisit(iso: string): void {
  try {
    window.localStorage.setItem(LAST_VISIT_KEY, iso);
  } catch {
    // Storage unavailable (private mode): the marker just resets next visit.
  }
}

/** The `since` to query with: the stored marker, else a week back from `now`. */
export function initialSince(now: Date): string {
  return readLastVisit() ?? new Date(now.getTime() - FIRST_VISIT_DAYS * 86_400_000).toISOString();
}
