import { useCallback, useState } from "react";
import { readPrefs, writePrefs, type ViewMode } from "./prefs";

export type { ViewMode };

/** Grid/list preference, remembered in the library settings cookie. */
export function useViewMode(): [ViewMode, (v: ViewMode) => void] {
  const [view, setView] = useState<ViewMode>(() => readPrefs().view);
  const set = useCallback((v: ViewMode) => {
    setView(v);
    writePrefs({ view: v });
  }, []);
  return [view, set];
}
