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

/**
 * A placement average that rests on fewer used plays than this is marked "few plays" (the average is
 * still shown). Placement has its own threshold: it counts plays, not decided plays. See `docs/ui-stats.md`.
 */
export const LOW_PLACEMENT_MIN_PLAYS = 3;

export function isLowPlacementSample(plays: number): boolean {
  return plays > 0 && plays < LOW_PLACEMENT_MIN_PLAYS;
}

/**
 * A rating that rests on fewer rated plays than this is marked "few plays" (the rating is still shown).
 * A rating moves most in its first plays, so it is not settled yet. See `docs/games-stats.md` (Rating).
 */
export const LOW_RATING_MIN_PLAYS = 5;

/** True when a rating rests on too few rated plays. No rated play means no rating: a dash, not marked. */
export function isLowRatingSample(ratedPlays: number): boolean {
  return ratedPlays > 0 && ratedPlays < LOW_RATING_MIN_PLAYS;
}
