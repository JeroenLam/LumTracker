import { useSetUiMode } from "@/features/preferences/api";
import type { UiMode } from "@/ui/prefs";

/** The escape hatch between layouts: saves the choice (server + cookie) and switches at once. */
export function ViewSwitch({ target }: { target: UiMode }) {
  const set = useSetUiMode();
  return (
    <button
      type="button"
      onClick={() => set.mutate(target)}
      className="inline-flex min-h-11 items-center rounded-md px-3 text-sm text-slate-600 underline hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
    >
      Switch to {target} view
    </button>
  );
}
