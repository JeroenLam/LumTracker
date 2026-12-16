import type { GameKind } from "./api";

/** The game kinds, in the order the pickers show them. Labels are shown to users. */
export const KINDS: readonly { value: GameKind; label: string }[] = [
  { value: "board", label: "Board game" },
  { value: "video", label: "Computer game" },
  { value: "web", label: "Web game" },
  { value: "other", label: "Other" },
];

/** The user-facing label of a kind ("Board game" for an unknown value, which the API never sends). */
export function kindLabel(kind: GameKind | string): string {
  return KINDS.find((k) => k.value === kind)?.label ?? "Board game";
}
