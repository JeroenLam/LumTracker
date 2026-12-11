/**
 * Scores are stored on the backend as 0-100 (the canonical scale) and shown as 0.5-10 in
 * half-point steps. Every conversion goes through these helpers.
 */
export const SCORE_MAX = 100;
export const STAR_STEP = 0.5;
export const STAR_MAX = 10;

/** Stored score (0-100) -> displayed value 0-10 in 0.5 steps; `null` stays `null`. */
export function scoreToStars(score: number | null | undefined): number | null {
  if (score === null || score === undefined || Number.isNaN(score)) return null;
  const clamped = Math.min(SCORE_MAX, Math.max(0, score));
  return Math.round(clamped / 10 / STAR_STEP) * STAR_STEP;
}

/** Displayed value (0-10, any step) -> stored score, snapped to the 0.5 grid. */
export function starsToScore(stars: number | null | undefined): number | null {
  if (stars === null || stars === undefined || Number.isNaN(stars)) return null;
  const clamped = Math.min(STAR_MAX, Math.max(0, stars));
  return Math.round(clamped / STAR_STEP) * STAR_STEP * 10;
}

/** "7.5", "8", or "-" when unscored. */
export function formatScore(score: number | null | undefined): string {
  const stars = scoreToStars(score);
  return stars === null ? "-" : String(stars);
}

/** Choices for the score select: 0.5 ... 10. */
export const SCORE_OPTIONS: readonly number[] = Array.from(
  { length: STAR_MAX / STAR_STEP },
  (_, i) => (i + 1) * STAR_STEP,
);
