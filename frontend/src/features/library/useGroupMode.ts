import { useCallback, useState } from "react";
import { DEFAULT_GROUP_MODE, GROUP_MODES, type GroupMode } from "./params";

export const GROUP_STORAGE_KEY = "lumtracker.library.group";

function read(): GroupMode {
  try {
    const v = localStorage.getItem(GROUP_STORAGE_KEY);
    return GROUP_MODES.find((m) => m === v) ?? DEFAULT_GROUP_MODE;
  } catch {
    return DEFAULT_GROUP_MODE;
  }
}

/** The saved library grouping (own groups by default), remembered in localStorage. */
export function useGroupMode(): [GroupMode, (m: GroupMode) => void] {
  const [mode, setMode] = useState<GroupMode>(read);
  const set = useCallback((m: GroupMode) => {
    setMode(m);
    try {
      localStorage.setItem(GROUP_STORAGE_KEY, m);
    } catch {
      /* storage unavailable: keep the choice for this visit only */
    }
  }, []);
  return [mode, set];
}
