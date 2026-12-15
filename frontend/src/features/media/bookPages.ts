/**
 * The page a reader can be set to: a whole number from 0 to the page count. With an unknown page
 * count there is no upper bound, but a page is never negative.
 */
export function clampPage(value: number, total: number | null): number {
  const whole = Number.isFinite(value) ? Math.trunc(value) : 0;
  const floor = Math.max(0, whole);
  return total === null ? floor : Math.min(floor, total);
}
