import type { Game, Play } from "./api";

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** `2-4 players`, `4 players`, `1+ players` or an empty string. */
export function playerRange(g: Pick<Game, "min_players" | "max_players">): string {
  const { min_players: lo, max_players: hi } = g;
  if (lo == null && hi == null) return "";
  if (lo != null && hi != null) return lo === hi ? `${lo} players` : `${lo}-${hi} players`;
  return lo != null ? `${lo}+ players` : `up to ${hi} players`;
}

export function playCount(n: number): string {
  return `${n} ${n === 1 ? "play" : "plays"}`;
}

/** The outcome of a play in words: who won, or that the group won or lost together. */
export function outcomeText(p: Play): string {
  if (p.cooperative) {
    if (p.results.length === 0) return "";
    return p.results.every((r) => r.is_winner) ? "Won together" : "Lost together";
  }
  if (p.winners.length === 0) return "No winner";
  return `Won by ${p.winners.map((w) => w.player_name).join(", ")}`;
}

/** `datetime-local` value (local time, minutes) for a date. */
export function toLocalInput(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
