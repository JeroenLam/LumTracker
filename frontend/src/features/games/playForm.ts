import type { Play, PlayCreate, PlayResultIn, Player } from "./api";
import { toLocalInput } from "./format";

/** One player's line in the play form; numbers stay strings until they are validated. */
export interface Row {
  playerId: number;
  name: string;
  score: string;
  rank: string;
  winner: boolean;
}

export interface PlayForm {
  gameId: number | null;
  /** The play group, or `null` for a play that belongs to none. Used unless the group follows the players. */
  groupId: number | null;
  /**
   * False until someone picks or clears the group: then the group follows the players' tags (see
   * `playGroupId`). A stored play is always edited as saved, so its form starts with this true.
   */
  groupEdited: boolean;
  playedAt: string;
  duration: string;
  location: string;
  notes: string;
  cooperative: boolean;
  /** The shared outcome of a cooperative play. */
  won: boolean;
  rows: Row[];
}

export const emptyForm = (groupId: number | null = null): PlayForm => ({
  gameId: null,
  groupId,
  groupEdited: false,
  playedAt: toLocalInput(new Date()),
  duration: "",
  location: "",
  notes: "",
  cooperative: false,
  won: true,
  rows: [],
});

const num = (s: string): number | null => (s.trim() === "" ? null : Number(s));

export type WinnerBasis = "marked" | "rank" | "score" | "none";

/**
 * Who wins a competitive play, by the same rules as the server (docs/games.md): explicit marks,
 * else the best (lowest) rank, else the highest score, else nobody. Used for the live preview.
 */
export function deriveWinners(rows: readonly Row[]): { ids: number[]; basis: WinnerBasis } {
  const marked = rows.filter((r) => r.winner);
  if (marked.length > 0) return { ids: marked.map((r) => r.playerId), basis: "marked" };
  const ranked = rows.filter((r) => num(r.rank) !== null && Number.isFinite(num(r.rank)));
  if (ranked.length > 0) {
    const best = Math.min(...ranked.map((r) => num(r.rank)!));
    return { ids: ranked.filter((r) => num(r.rank) === best).map((r) => r.playerId), basis: "rank" };
  }
  const scored = rows.filter((r) => num(r.score) !== null && Number.isFinite(num(r.score)));
  if (scored.length > 0) {
    const best = Math.max(...scored.map((r) => num(r.score)!));
    return { ids: scored.filter((r) => num(r.score) === best).map((r) => r.playerId), basis: "score" };
  }
  return { ids: [], basis: "none" };
}

/** Messages that mirror the server's rules, so most mistakes are caught before the request. */
export function validatePlay(f: PlayForm): string[] {
  const errors: string[] = [];
  if (f.gameId === null) errors.push("Choose a game.");
  if (!f.playedAt || Number.isNaN(new Date(f.playedAt).getTime())) errors.push("Enter when the game was played.");
  if (f.duration.trim() !== "") {
    const d = Number(f.duration);
    if (!Number.isInteger(d) || d < 0) errors.push("Duration must be a whole number of minutes.");
  }
  if (f.rows.length === 0) {
    errors.push("A play needs at least one player.");
    return errors;
  }
  const ids = f.rows.map((r) => r.playerId);
  if (new Set(ids).size !== ids.length) errors.push("A player can only appear once in a play.");
  for (const r of f.rows) {
    if (r.score.trim() !== "" && !Number.isFinite(Number(r.score))) {
      errors.push(`The score of ${r.name} must be a number.`);
    }
    if (!f.cooperative && r.rank.trim() !== "") {
      const k = Number(r.rank);
      if (!Number.isInteger(k) || k < 1) errors.push(`The rank of ${r.name} must be 1 or higher.`);
    }
  }
  return errors;
}

/**
 * The group all these players share, by the server's rule (docs/games.md, Player tags and inference):
 * every player carries the same non-null tag. `null` when they do not, or when there are none.
 */
export function inferGroup(
  playerIds: readonly number[],
  players: readonly Player[],
): { id: number; name: string } | null {
  if (playerIds.length === 0) return null;
  const tagged = playerIds.map((id) => players.find((p) => p.id === id));
  const first = tagged[0];
  if (!first || first.group_id == null) return null;
  if (!tagged.every((p) => p?.group_id === first.group_id)) return null;
  return { id: first.group_id, name: first.group_name ?? "" };
}

/** The group the play is filed in: the one shown, which follows the players' tags until it is changed. */
export function playGroupId(f: PlayForm, players: readonly Player[]): number | null {
  if (f.groupEdited) return f.groupId;
  return inferGroup(f.rows.map((r) => r.playerId), players)?.id ?? f.groupId;
}

/** The request body for a valid form. */
export function toPayload(f: PlayForm): PlayCreate {
  const explicit = !f.cooperative && f.rows.some((r) => r.winner);
  const results: PlayResultIn[] = f.rows.map((r) => ({
    player_id: r.playerId,
    score: num(r.score),
    rank: f.cooperative ? null : num(r.rank),
    // Cooperative: everyone shares the outcome. Competitive: marks are sent only when someone is
    // marked (all others false); otherwise the server derives the winner from ranks or scores.
    is_winner: f.cooperative ? f.won : explicit ? r.winner : null,
  }));
  return {
    game_id: f.gameId!,
    played_at: new Date(f.playedAt).toISOString(),
    duration_minutes: num(f.duration),
    location: f.location.trim() || null,
    notes: f.notes.trim() || null,
    cooperative: f.cooperative,
    group_id: f.groupId,
    results,
  };
}

const LAST_GROUP_KEY = "lumtracker.games.lastGroup";

/**
 * The group the last saved play was filed in: a group id, `null` for "no group", or `undefined`
 * when no play was saved in this browser yet. Only a preference for the form's default.
 */
export function rememberedGroup(): number | null | undefined {
  try {
    const raw = window.localStorage.getItem(LAST_GROUP_KEY);
    if (raw === null) return undefined;
    const n = Number(raw);
    return Number.isInteger(n) && n > 0 ? n : null;
  } catch {
    return undefined;
  }
}

export function rememberGroup(groupId: number | null): void {
  try {
    window.localStorage.setItem(LAST_GROUP_KEY, groupId === null ? "0" : String(groupId));
  } catch {
    // Storage can be unavailable (private mode); the default then simply stays "no group".
  }
}

/** Form state for editing a stored play. */
export function fromPlay(p: Play): PlayForm {
  const rows: Row[] = p.results.map((r) => ({
    playerId: r.player_id,
    name: r.player_name,
    score: r.score === null ? "" : String(r.score),
    rank: r.rank === null ? "" : String(r.rank),
    winner: r.is_winner,
  }));
  // When ranks or scores alone explain the stored winners, leave the marks off so that editing a
  // score or rank keeps deciding the winner; otherwise the stored winners are explicit marks.
  let shown = rows;
  if (!p.cooperative) {
    const stored = rows.filter((r) => r.winner).map((r) => r.playerId).sort();
    const derived = deriveWinners(rows.map((r) => ({ ...r, winner: false })));
    if (stored.length > 0 && derived.basis !== "none" && JSON.stringify([...derived.ids].sort()) === JSON.stringify(stored)) {
      shown = rows.map((r) => ({ ...r, winner: false }));
    }
  }
  return {
    gameId: p.game_id,
    playedAt: toLocalInput(new Date(p.played_at)),
    duration: p.duration_minutes === null ? "" : String(p.duration_minutes),
    location: p.location ?? "",
    notes: p.notes ?? "",
    cooperative: p.cooperative,
    groupId: p.group_id,
    groupEdited: true,
    won: p.cooperative ? rows.every((r) => r.winner) : true,
    rows: shown,
  };
}
