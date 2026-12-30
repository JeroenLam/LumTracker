import type { Play } from "./api";

type Result = Play["results"][number];

/**
 * Orders a play's results for display: by rank (best first), then by score (highest first),
 * then by name. A result with no rank or score sorts after those that have one.
 */
export function sortResults(results: Result[]): Result[] {
  const rank = (r: Result) => r.rank ?? Number.POSITIVE_INFINITY;
  const score = (r: Result) => r.score ?? Number.NEGATIVE_INFINITY;
  return [...results].sort(
    (a, b) =>
      rank(a) - rank(b) ||
      score(b) - score(a) ||
      a.player_name.localeCompare(b.player_name),
  );
}
