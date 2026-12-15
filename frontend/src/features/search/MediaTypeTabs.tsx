import { mediaTypesOfModule } from "@/modules/registry";
import { useCurrentModule } from "@/modules/useCurrentModule";

const tab = (active: boolean) =>
  `rounded-full px-3 py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-brand-500 ${
    active
      ? "bg-brand-600 text-white"
      : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
  }`;

/** "All" plus one tab per media type of the current module. `value` null means all. */
export function MediaTypeTabs({ value, onChange }: { value: string | null; onChange: (v: string | null) => void }) {
  const module = useCurrentModule();
  const items = [{ id: null as string | null, label: "All" }, ...mediaTypesOfModule(module.id).map((t) => ({ id: t.id, label: t.label }))];
  return (
    <div role="group" aria-label="Media type" className="flex flex-wrap gap-2">
      {items.map((t) => (
        <button
          key={t.id ?? "all"}
          type="button"
          aria-pressed={value === t.id}
          onClick={() => onChange(t.id)}
          className={tab(value === t.id)}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}
