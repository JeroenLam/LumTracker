import { useWatchRegions } from "./api";

interface Props {
  id: string;
  label: string;
  value: string | null;
  disabled?: boolean;
  onChange: (region: string) => void;
  /** Visually hide the label (an inline picker next to a heading). */
  hideLabel?: boolean;
}

/** A country picker; an unset value shows the "Choose a region" placeholder. */
export function RegionSelect({
  id,
  label,
  value,
  disabled,
  onChange,
  hideLabel,
}: Props) {
  const regions = useWatchRegions();
  return (
    <span className="inline-flex items-center gap-2">
      <label
        htmlFor={id}
        className={hideLabel ? "sr-only" : "text-sm font-medium"}
      >
        {label}
      </label>
      <select
        id={id}
        value={value ?? ""}
        disabled={disabled || !regions.data}
        onChange={(e) => e.target.value && onChange(e.target.value)}
        className="rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
      >
        {value === null && <option value="">Choose a region…</option>}
        {value !== null && !regions.data?.some((r) => r.code === value) && (
          <option value={value}>{value}</option>
        )}
        {(regions.data ?? []).map((r) => (
          <option key={r.code} value={r.code}>
            {r.name}
          </option>
        ))}
      </select>
    </span>
  );
}
