import { useState, type FormEvent } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import type { Game, GameCreate, GameKind } from "./api";
import { KINDS } from "./kinds";
import { field, primary, secondary } from "./ui";

const toInt = (s: string): number | null => (s.trim() === "" ? null : Number(s));

/** Add or edit a game by hand: name, kind, year, players, time, notes and an optional image URL. */
export function GameForm({
  initial,
  submitLabel,
  pending,
  error,
  onSubmit,
  onCancel,
}: {
  initial?: Game;
  submitLabel: string;
  pending: boolean;
  error: unknown;
  onSubmit: (body: GameCreate) => void;
  onCancel?: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [kind, setKind] = useState<GameKind>(initial?.kind ?? "board");
  const [year, setYear] = useState(initial?.year?.toString() ?? "");
  const [min, setMin] = useState(initial?.min_players?.toString() ?? "");
  const [max, setMax] = useState(initial?.max_players?.toString() ?? "");
  const [time, setTime] = useState(initial?.playing_time_minutes?.toString() ?? "");
  const [image, setImage] = useState(initial?.image_url ?? "");
  const [notes, setNotes] = useState(initial?.notes ?? "");
  const [problem, setProblem] = useState<string | null>(null);

  function submit(e: FormEvent) {
    e.preventDefault();
    const nums = { year: toInt(year), min_players: toInt(min), max_players: toInt(max), playing_time_minutes: toInt(time) };
    const bad = Object.values(nums).some((v) => v !== null && (!Number.isInteger(v) || v < 1));
    if (!name.trim()) return setProblem("A game needs a name.");
    if (bad) return setProblem("Year, players and playing time must be whole numbers of 1 or more.");
    if (nums.min_players !== null && nums.max_players !== null && nums.min_players > nums.max_players) {
      return setProblem("The minimum number of players cannot be more than the maximum.");
    }
    setProblem(null);
    onSubmit({
      name: name.trim(),
      kind,
      ...nums,
      image_url: image.trim() || null,
      notes: notes.trim() || null,
    });
  }

  const label = "flex flex-col gap-1 text-sm";
  return (
    <form onSubmit={submit} className="space-y-3" aria-label={submitLabel}>
      <label className={label}>
        Name
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={256} required className={field} />
      </label>
      <label className={label}>
        Kind
        <select value={kind} onChange={(e) => setKind(e.target.value as GameKind)} className={`${field} max-w-full sm:max-w-xs`}>
          {KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </select>
      </label>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <label className={label}>
          Year
          <input inputMode="numeric" value={year} onChange={(e) => setYear(e.target.value)} className={`${field} w-full`} />
        </label>
        <label className={label}>
          Min players
          <input inputMode="numeric" value={min} onChange={(e) => setMin(e.target.value)} className={`${field} w-full`} />
        </label>
        <label className={label}>
          Max players
          <input inputMode="numeric" value={max} onChange={(e) => setMax(e.target.value)} className={`${field} w-full`} />
        </label>
        <label className={label}>
          Playing time (min)
          <input inputMode="numeric" value={time} onChange={(e) => setTime(e.target.value)} className={`${field} w-full`} />
        </label>
      </div>
      <label className={label}>
        Image URL (optional)
        <input type="url" value={image} onChange={(e) => setImage(e.target.value)} maxLength={1024} className={field} />
      </label>
      <label className={label}>
        Notes
        <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} className={field} />
      </label>
      {problem && (
        <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {problem}
        </p>
      )}
      {error != null && <ErrorMessage error={error} />}
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={pending} className={primary}>
          {submitLabel}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} className={secondary}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
