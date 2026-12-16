import type { GameKind } from "./api";
import { kindLabel } from "./kinds";

/** A small label naming the kind of a game (cards, the game page, the play form). */
export function KindBadge({ kind, className = "" }: { kind: GameKind | string; className?: string }) {
  return (
    <span
      data-kind={kind}
      className={`inline-flex items-center rounded bg-slate-100 px-1.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-200 ${className}`}
    >
      {kindLabel(kind)}
    </span>
  );
}
