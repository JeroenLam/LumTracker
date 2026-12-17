/**
 * A win rate that rests on fewer decided plays than this is marked "few plays" (muted, with a tooltip).
 * This is the only place the threshold is defined; see `docs/games-stats.md` (Sample size).
 */
export const LOW_SAMPLE_MIN_DECIDED = 5;

/**
 * True when a win rate rests on too few decided plays. A rate with no decided play is shown as a dash,
 * so there is nothing to mark and it is not low-sample. `decided` is `null` when the API does not give it.
 */
export function isLowSample(decided: number | null): boolean {
  return decided !== null && decided > 0 && decided < LOW_SAMPLE_MIN_DECIDED;
}
