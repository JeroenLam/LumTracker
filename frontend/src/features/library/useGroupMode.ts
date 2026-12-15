import { useCallback, useState } from "react";
import type { GroupMode } from "./params";
import { useCurrentModule } from "@/modules/useCurrentModule";
import { readPrefs, writePrefs } from "./prefs";

/** The saved library grouping (own groups by default), remembered in the library settings cookie. */
export function useGroupMode(): [GroupMode, (m: GroupMode) => void] {
  const module = useCurrentModule().id;
  const [mode, setMode] = useState<GroupMode>(() => readPrefs(module).group);
  const set = useCallback((m: GroupMode) => {
    setMode(m);
    writePrefs({ group: m }, module);
  }, [module]);
  return [mode, set];
}
