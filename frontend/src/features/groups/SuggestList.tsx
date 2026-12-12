import { useState } from "react";
import { mediaType } from "@/config/mediaTypes";
import type { Suggestion } from "./api";
import { field, primary } from "./ui";

export interface Pick {
  entry_id: number;
  label: string | null;
}

/**
 * Franchise-based candidates: tick the entries to put in the group and adjust their labels.
 * Entries that already sit in a group cannot be picked.
 */
export function SuggestList({
  suggestion,
  confirmLabel,
  busy,
  onConfirm,
}: {
  suggestion: Suggestion;
  confirmLabel: string;
  busy?: boolean;
  onConfirm: (picks: Pick[]) => void;
}) {
  const free = suggestion.candidates.filter((c) => c.group_id === null);
  const [checked, setChecked] = useState(
    () => new Set(free.map((c) => c.entry.id)),
  );
  const [labels, setLabels] = useState<Record<number, string>>(() =>
    Object.fromEntries(
      suggestion.candidates.map((c) => [c.entry.id, c.suggested_label ?? ""]),
    ),
  );
  if (suggestion.candidates.length === 0) {
    return (
      <p className="text-sm text-slate-500">
        No related works of this franchise are in your library.
      </p>
    );
  }
  const picks = suggestion.candidates
    .filter((c) => checked.has(c.entry.id))
    .map((c) => ({
      entry_id: c.entry.id,
      label: labels[c.entry.id]?.trim() || null,
    }));
  return (
    <div className="space-y-2">
      <ul aria-label="Suggested members" className="space-y-1 text-sm">
        {suggestion.candidates.map((c) => {
          const taken = c.group_id !== null;
          return (
            <li key={c.entry.id} className="flex flex-wrap items-center gap-2">
              <input
                type="checkbox"
                aria-label={`Include ${c.entry.media.title}`}
                disabled={taken}
                checked={checked.has(c.entry.id)}
                onChange={(e) => {
                  const next = new Set(checked);
                  if (e.target.checked) next.add(c.entry.id);
                  else next.delete(c.entry.id);
                  setChecked(next);
                }}
              />
              <span className="min-w-0 flex-1">
                {c.entry.media.title}
                <span className="ml-2 text-slate-500">
                  {mediaType(c.entry.media.media_type).label}
                </span>
                {taken && (
                  <span className="ml-2 text-xs text-slate-500">
                    already in a group
                  </span>
                )}
              </span>
              <input
                aria-label={`Label for ${c.entry.media.title}`}
                value={labels[c.entry.id] ?? ""}
                disabled={taken}
                placeholder="Label"
                maxLength={100}
                onChange={(e) =>
                  setLabels({ ...labels, [c.entry.id]: e.target.value })
                }
                className={`${field} w-32`}
              />
            </li>
          );
        })}
      </ul>
      <button
        type="button"
        disabled={busy || picks.length === 0}
        onClick={() => onConfirm(picks)}
        className={primary}
      >
        {confirmLabel}
      </button>
    </div>
  );
}
