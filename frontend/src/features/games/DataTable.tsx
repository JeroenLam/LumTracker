import { useId, useState, type ReactNode } from "react";
import { useIsMobile } from "@/ui/useUiMode";
import { field } from "./ui";

export interface Column<T> {
  id: string;
  header: string;
  render: (row: T) => ReactNode;
  /** Sortable when given; `null` values always sort last. */
  sort?: (row: T) => number | string | null;
  numeric?: boolean;
  /** The row's title: the first cell on desktop, the card heading on mobile. Exactly one. */
  primary?: boolean;
}

export type SortState = { id: string; dir: "asc" | "desc" };

interface Props<T> {
  /** Accessible name of the table / list. */
  label: string;
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string | number;
  defaultSort: SortState;
  /** Makes rows expandable: the title becomes a toggle revealing this. */
  detail?: (row: T) => ReactNode;
  /** Name of a row for the toggle's accessible label. */
  rowName?: (row: T) => string;
}

function sorted<T>(rows: T[], columns: Column<T>[], s: SortState): T[] {
  const col = columns.find((c) => c.id === s.id);
  if (!col?.sort) return rows;
  const get = col.sort;
  const sign = s.dir === "asc" ? 1 : -1;
  return rows
    .map((r, i) => ({ r, i, v: get(r) }))
    .sort((a, b) => {
      if (a.v === null || b.v === null) return a.v === b.v ? a.i - b.i : a.v === null ? 1 : -1;
      const c = typeof a.v === "string" ? a.v.localeCompare(b.v as string) : a.v - (b.v as number);
      return c ? sign * c : a.i - b.i;
    })
    .map((x) => x.r);
}

/**
 * A sortable table on desktop that turns into a list of stacked cards in mobile mode (one
 * `label: value` line per column, a "Sort by" select instead of the header buttons).
 */
export function DataTable<T>({ label, columns, rows, rowKey, defaultSort, detail, rowName }: Props<T>) {
  const mobile = useIsMobile();
  const baseId = useId();
  const [sort, setSort] = useState<SortState>(defaultSort);
  const [open, setOpen] = useState<ReadonlySet<string | number>>(new Set());
  const data = sorted(rows, columns, sort);
  const primary = columns.find((c) => c.primary) ?? columns[0]!;
  const others = columns.filter((c) => c !== primary);
  const sortable = columns.filter((c) => c.sort);
  const toggle = (k: string | number) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (!next.delete(k)) next.add(k);
      return next;
    });
  const panelId = (k: string | number) => `${baseId}-${k}`;
  const title = (row: T) => {
    const k = rowKey(row);
    if (!detail) return primary.render(row);
    const isOpen = open.has(k);
    return (
      <button
        type="button"
        aria-expanded={isOpen}
        aria-controls={panelId(k)}
        aria-label={`${rowName ? rowName(row) : String(k)}: ${isOpen ? "hide" : "show"} games`}
        onClick={() => toggle(k)}
        className={`inline-flex items-center gap-1.5 text-left font-medium text-brand-700 dark:text-brand-500 ${mobile ? "min-h-11" : ""}`}
      >
        <span aria-hidden="true">{isOpen ? "▾" : "▸"}</span>
        <span>{primary.render(row)}</span>
      </button>
    );
  };

  if (mobile) {
    return (
      <div>
        {sortable.length > 0 && (
          <div className="mb-2 flex items-center gap-2">
            <label className="flex items-center gap-2 text-sm">
              Sort by
              <select
                className={field}
                value={sort.id}
                onChange={(e) => setSort({ id: e.target.value, dir: sort.dir })}
              >
                {sortable.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.header}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className={`${field} px-3`}
              onClick={() => setSort({ ...sort, dir: sort.dir === "asc" ? "desc" : "asc" })}
            >
              {sort.dir === "asc" ? "Ascending" : "Descending"}
            </button>
          </div>
        )}
        <ul aria-label={label} className="space-y-2">
          {data.map((row) => {
            const k = rowKey(row);
            return (
              <li
                key={k}
                className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="font-medium">{title(row)}</div>
                <dl className="mt-1 grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
                  {others.map((c) => (
                    <div key={c.id} className="contents">
                      <dt className="text-slate-600 dark:text-slate-400">{c.header}</dt>
                      <dd className="min-w-0 text-right tabular-nums">{c.render(row)}</dd>
                    </div>
                  ))}
                </dl>
                {detail && open.has(k) && (
                  <div id={panelId(k)} className="mt-2 border-t border-slate-200 pt-2 dark:border-slate-800">
                    {detail(row)}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      </div>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table aria-label={label} className="w-full text-sm">
        <thead className="text-left text-slate-600 dark:text-slate-400">
          <tr>
            {columns.map((c) => {
              const active = sort.id === c.id;
              return (
                <th
                  key={c.id}
                  scope="col"
                  aria-sort={c.sort ? (active ? (sort.dir === "asc" ? "ascending" : "descending") : "none") : undefined}
                  className={`py-1 pr-3 font-medium ${c.numeric ? "text-right" : ""}`}
                >
                  {c.sort ? (
                    <button
                      type="button"
                      className="font-medium hover:underline"
                      onClick={() =>
                        setSort(active ? { id: c.id, dir: sort.dir === "asc" ? "desc" : "asc" } : { id: c.id, dir: "desc" })
                      }
                    >
                      {c.header}
                      <span aria-hidden="true">{active ? (sort.dir === "asc" ? " ▲" : " ▼") : ""}</span>
                    </button>
                  ) : (
                    c.header
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {data.map((row) => {
            const k = rowKey(row);
            return (
              <FragmentRows key={k}>
                <tr className="border-t border-slate-200 dark:border-slate-800">
                  {columns.map((c) =>
                    c === primary ? (
                      <th key={c.id} scope="row" className="py-1.5 pr-3 text-left font-medium">
                        {title(row)}
                      </th>
                    ) : (
                      <td key={c.id} className={`py-1.5 pr-3 tabular-nums ${c.numeric ? "text-right" : ""}`}>
                        {c.render(row)}
                      </td>
                    ),
                  )}
                </tr>
                {detail && open.has(k) && (
                  <tr>
                    <td id={panelId(k)} colSpan={columns.length} className="bg-slate-50 px-3 py-2 dark:bg-slate-950">
                      {detail(row)}
                    </td>
                  </tr>
                )}
              </FragmentRows>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function FragmentRows({ children }: { children: ReactNode }) {
  return <>{children}</>;
}

/** A small "?" button revealing an explanation on hover, focus or tap. */
export function Tip({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  const mobile = useIsMobile();
  const [open, setOpen] = useState(false);
  return (
    <span className="relative inline-block align-middle">
      <button
        type="button"
        aria-label={label}
        aria-describedby={open ? id : undefined}
        aria-expanded={open}
        onClick={() => setOpen(true)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
        className={`inline-flex ${mobile ? "size-11" : "size-5"} items-center justify-center rounded-full border border-slate-400 text-xs text-slate-600 hover:bg-slate-100 dark:border-slate-500 dark:text-slate-300 dark:hover:bg-slate-800`}
      >
        ?
      </button>
      {open && (
        <span
          id={id}
          role="tooltip"
          className="absolute left-0 top-full z-10 mt-1 w-56 rounded-md border border-slate-300 bg-white p-2 text-left text-xs font-normal text-slate-800 shadow-lg dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
        >
          {children}
        </span>
      )}
    </span>
  );
}
