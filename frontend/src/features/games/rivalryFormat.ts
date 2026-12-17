import type { RivalryCell, RivalryPlayer } from "./statsApi";

const NEUTRAL = "bg-slate-100 dark:bg-slate-800";
const WIN_LIGHT = "bg-[#0072B2]/20";
const WIN_STRONG = "bg-[#0072B2]/45";
const LOSS_LIGHT = "bg-[#E69F00]/20";
const LOSS_STRONG = "bg-[#E69F00]/45";

/** Names as they read in the matrix: the application user is "you" (the "me" player). */
export function playerLabel(p: Pick<RivalryPlayer, "name" | "is_me">): string {
  return p.is_me ? `${p.name} (you)` : p.name;
}

/**
 * Background of a cell, from the wins share of its decided plays: blue when the row player placed
 * above more often, orange when less often, a darker shade for a clear lead (3 in 4 or more, or 1 in
 * 4 or fewer). The numbers are written in the cell too, so colour is never the only cue.
 */
export function cellTone(c: Pick<RivalryCell, "wins" | "losses" | "decided_plays">): string {
  if (c.decided_plays === 0 || c.wins === c.losses) return NEUTRAL;
  const share = c.wins / c.decided_plays;
  const strong = share >= 0.75 || share <= 0.25;
  if (c.wins > c.losses) return strong ? WIN_STRONG : WIN_LIGHT;
  return strong ? LOSS_STRONG : LOSS_LIGHT;
}

/** The full reading of one cell: what screen readers hear and what the hover title shows. */
export function describeCell(row: string, col: string, c: RivalryCell): string {
  const parts = [
    `${row} placed above ${col} in ${c.wins}`,
    `${col} above ${row} in ${c.losses}`,
    `tied in ${c.ties}`,
    `${c.undecided_plays} undecided`,
  ];
  return `${parts.join(", ")}. ${c.plays} ${c.plays === 1 ? "play" : "plays"} together.`;
}

