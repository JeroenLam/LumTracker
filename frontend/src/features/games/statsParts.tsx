import type { ReactNode } from "react";
import { KINDS } from "./kinds";
import { card, field, secondary } from "./ui";
import type { FilterKey, StatsFilterValues } from "./statsQuery";

export function Tile({ label, children, sub }: { label: ReactNode; children: ReactNode; sub?: ReactNode }) {
  return (
    <div className={card}>
      <dt className="text-sm text-slate-600 dark:text-slate-400">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums">{children}</dd>
      {sub && <dd className="mt-0.5 text-sm text-slate-600 dark:text-slate-400">{sub}</dd>}
    </div>
  );
}

export function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="space-y-2">
      <h2 id={id} className="text-lg font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

interface Option {
  id: number;
  name: string;
  archived?: boolean;
}

/**
 * The filter bar of both stats pages: period, group, kind and game. A value the lists do not know
 * still shows (as "Game 12" and so on) so the URL and the picker agree.
 */
export function StatsFilters({
  values,
  years,
  games,
  groups,
  onChange,
  onClear,
  filtered,
}: {
  values: StatsFilterValues;
  years: number[];
  games: Option[];
  groups: Option[];
  onChange: (key: FilterKey, value: string) => void;
  onClear: () => void;
  filtered: boolean;
}) {
  const { year, gameId, groupId, kind } = values;
  const cls = "flex max-w-full min-w-0 flex-col gap-1 text-sm";
  const sel = `${field} max-w-full`;
  return (
    <div className="flex flex-wrap items-end gap-3" role="group" aria-label="Filters">
      <label className={cls}>
        Period
        <select value={year ?? ""} onChange={(e) => onChange("year", e.target.value)} className={sel}>
          <option value="">All time</option>
          {years.map((y) => (
            <option key={y} value={y}>
              {y}
            </option>
          ))}
        </select>
      </label>
      <label className={cls}>
        Group
        <select value={groupId ?? ""} onChange={(e) => onChange("group", e.target.value)} className={sel}>
          <option value="">All groups</option>
          {groupId !== undefined && !groups.some((g) => g.id === groupId) && (
            <option value={groupId}>Group {groupId}</option>
          )}
          {groups.map((g) => (
            <option key={g.id} value={g.id}>
              {g.name}
              {g.archived ? " (archived)" : ""}
            </option>
          ))}
        </select>
      </label>
      <label className={cls}>
        Kind
        <select value={kind ?? ""} onChange={(e) => onChange("kind", e.target.value)} className={sel}>
          <option value="">All kinds</option>
          {KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </select>
      </label>
      <label className={cls}>
        Game
        <select value={gameId ?? ""} onChange={(e) => onChange("game", e.target.value)} className={sel}>
          <option value="">All games</option>
          {gameId !== undefined && !games.some((g) => g.id === gameId) && <option value={gameId}>Game {gameId}</option>}
          {games.map((g) => (
            <option key={g.id} value={g.id}>
              {g.name}
            </option>
          ))}
        </select>
      </label>
      {filtered && (
        <button type="button" className={secondary} onClick={onClear}>
          Clear filters
        </button>
      )}
    </div>
  );
}
