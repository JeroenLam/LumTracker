import { useCallback, useState } from "react";
import type { GroupMode } from "./params";
import { readPrefs, writePrefs } from "./prefs";

/** The saved library grouping (own groups by default), remembered in the library settings cookie. */
export function useGroupMode(): [GroupMode, (m: GroupMode) => void] {
  const [mode, setMode] = useState<GroupMode>(() => readPrefs().group);
  const set = useCallback((m: GroupMode) => {
    setMode(m);
    writePrefs({ group: m });
  }, []);
  return [mode, set];
}
