import { useCallback, useState } from "react";

export type ViewMode = "grid" | "list";
export const VIEW_STORAGE_KEY = "lumtracker.library.view";

function read(): ViewMode {
  try {
    return localStorage.getItem(VIEW_STORAGE_KEY) === "list" ? "list" : "grid";
  } catch {
    return "grid";
  }
}

/** Grid/list preference, remembered in localStorage. */
export function useViewMode(): [ViewMode, (v: ViewMode) => void] {
  const [view, setView] = useState<ViewMode>(read);
  const set = useCallback((v: ViewMode) => {
    setView(v);
    try {
      localStorage.setItem(VIEW_STORAGE_KEY, v);
    } catch {
      /* storage unavailable: keep the choice for this visit only */
    }
  }, []);
  return [view, set];
}
