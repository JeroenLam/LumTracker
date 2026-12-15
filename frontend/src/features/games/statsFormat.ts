import { formatMinutes } from "@/features/stats/format";

/** `0.5` -> "50%", `0.125` -> "12.5%", `null` -> "–" (no decided plays). */
export function pct(rate: number | null): string {
  return rate === null ? "–" : `${Math.round(rate * 1000) / 10}%`;
}

/** Hours (as the API reports them) in the days/hours/minutes format of the Watch stats page. */
export function formatHours(hours: number): string {
  return formatMinutes(Math.round(hours * 60));
}

/** The signed head-to-head streak: `+3` = I won the last three, `-2` = they won the last two. */
export function streakLabel(n: number): string {
  return n > 0 ? `+${n}` : n < 0 ? `-${-n}` : "0";
}

export function streakWords(n: number, name: string): string {
  if (n === 0) return "no streak";
  const who = n > 0 ? "you" : name;
  const k = Math.abs(n);
  return `${who}, ${k} ${k === 1 ? "win" : "wins"} in a row`;
}

export const num = (n: number | null, digits = 1): string =>
  n === null ? "–" : String(Math.round(n * 10 ** digits) / 10 ** digits);
