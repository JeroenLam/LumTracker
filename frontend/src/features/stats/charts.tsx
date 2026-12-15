import type { ReactNode } from "react";

/**
 * Chart primitives. Marks use one colour-blind-safe hue (Okabe-Ito blue, lighter on dark
 * backgrounds) and every value is also printed as text; each chart carries an `aria-label`
 * summary and a "Show data as table" disclosure as its text alternative.
 */
export interface Datum {
  label: string;
  value: number;
}

const MARK = "fill-[#0072B2] dark:fill-[#56B4E9]";
const BAR_BG = "bg-[#0072B2] dark:bg-[#56B4E9]";

function summary(title: string, data: Datum[], unit: string): string {
  const parts = data.map((d) => `${d.label}: ${d.value}`).join(", ");
  return `${title} (${unit}). ${parts || "No data"}`;
}

function DataTable({
  title,
  data,
  unit,
}: {
  title: string;
  data: Datum[];
  unit: string;
}) {
  return (
    <details className="mt-2 text-sm">
      <summary className="cursor-pointer text-slate-600 dark:text-slate-400">
        Show data as table<span className="sr-only">: {title}</span>
      </summary>
      <table className="mt-1 w-full max-w-sm text-left">
        <caption className="sr-only">{title}</caption>
        <thead>
          <tr>
            <th scope="col" className="py-1 pr-4 font-medium">
              Label
            </th>
            <th scope="col" className="py-1 text-right font-medium">
              {unit}
            </th>
          </tr>
        </thead>
        <tbody>
          {data.map((d) => (
            <tr
              key={d.label}
              className="border-t border-slate-200 dark:border-slate-800"
            >
              <th scope="row" className="py-1 pr-4 font-normal">
                {d.label}
              </th>
              <td className="py-1 text-right tabular-nums">{d.value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

export function ChartCard({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <figure className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <figcaption className="mb-3 font-semibold">{title}</figcaption>
      {children}
    </figure>
  );
}

/** Horizontal bars with the value printed next to each; for categories with long labels. */
export function HBarChart({
  title,
  data,
  unit = "count",
}: {
  title: string;
  data: Datum[];
  unit?: string;
}) {
  const max = Math.max(1, ...data.map((d) => d.value));
  return (
    <ChartCard title={title}>
      {data.length === 0 ? (
        <p className="text-sm text-slate-500">No data for this period.</p>
      ) : (
        <>
          <div
            role="img"
            aria-label={summary(title, data, unit)}
            className="space-y-1.5"
          >
            {data.map((d) => (
              <div
                key={d.label}
                aria-hidden="true"
                className="grid grid-cols-[8rem_1fr_2.5rem] items-center gap-2 text-sm"
              >
                <span className="truncate" title={d.label}>
                  {d.label}
                </span>
                <span className="h-3 rounded-sm bg-slate-100 dark:bg-slate-800">
                  <span
                    className={`block h-3 rounded-sm ${BAR_BG}`}
                    style={{ width: `${(d.value / max) * 100}%` }}
                  />
                </span>
                <span className="text-right tabular-nums">{d.value}</span>
              </div>
            ))}
          </div>
          <DataTable title={title} data={data} unit={unit} />
        </>
      )}
    </ChartCard>
  );
}

/** Vertical columns (SVG) for ordered series such as months or score buckets. */
export function ColumnChart({
  title,
  data,
  unit = "count",
  shortLabel = (l: string) => l,
}: {
  title: string;
  data: Datum[];
  unit?: string;
  shortLabel?: (label: string) => string;
}) {
  const W = 480;
  const H = 160;
  const pad = 20;
  const max = Math.max(1, ...data.map((d) => d.value));
  const slot = (W - 2 * pad) / Math.max(1, data.length);
  const empty = data.every((d) => d.value === 0);
  return (
    <ChartCard title={title}>
      {empty ? (
        <p className="text-sm text-slate-500">No data for this period.</p>
      ) : (
        <>
          <svg
            viewBox={`0 0 ${W} ${H + 24}`}
            role="img"
            aria-label={summary(title, data, unit)}
            className="w-full"
          >
            <line
              x1={pad}
              x2={W - pad}
              y1={H}
              y2={H}
              className="stroke-slate-300 dark:stroke-slate-700"
            />
            {data.map((d, i) => {
              const h = (d.value / max) * (H - 18);
              const x = pad + i * slot + slot * 0.15;
              return (
                <g key={d.label}>
                  <rect
                    x={x}
                    y={H - h}
                    width={slot * 0.7}
                    height={h}
                    rx={2}
                    className={MARK}
                  />
                  {d.value > 0 && (
                    <text
                      x={x + slot * 0.35}
                      y={H - h - 4}
                      textAnchor="middle"
                      className="fill-slate-700 text-[0.625rem] dark:fill-slate-200"
                    >
                      {d.value}
                    </text>
                  )}
                  <text
                    x={x + slot * 0.35}
                    y={H + 14}
                    textAnchor="middle"
                    className="fill-slate-600 text-[0.625rem] dark:fill-slate-400"
                  >
                    {shortLabel(d.label)}
                  </text>
                </g>
              );
            })}
          </svg>
          <DataTable title={title} data={data} unit={unit} />
        </>
      )}
    </ChartCard>
  );
}
