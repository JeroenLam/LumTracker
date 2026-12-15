import { useCallback, useState } from "react";
import { useCurrentModule } from "@/modules/useCurrentModule";
import { readPrefs, writePrefs, type ViewMode } from "./prefs";

export type { ViewMode };

/** Grid/list preference, remembered in the library settings cookie. */
export function useViewMode(): [ViewMode, (v: ViewMode) => void] {
  const module = useCurrentModule().id;
  const [view, setView] = useState<ViewMode>(() => readPrefs(module).view);
  const set = useCallback((v: ViewMode) => {
    setView(v);
    writePrefs({ view: v }, module);
  }, [module]);
  return [view, set];
}

/** Tailwind classes of an entry list: the card grid, or the stacked rows. */
export const listClass = (view: ViewMode) =>
  view === "grid"
    ? "grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6"
    : "flex flex-col gap-2";
