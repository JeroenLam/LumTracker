import { useCallback, useState } from "react";
import { useCurrentModule } from "@/modules/useCurrentModule";
import { readPrefs, writePrefs } from "./prefs";

/** Whether completed entries are left out of the library, remembered in the library settings cookie. */
export function useHideCompleted(): [boolean, (hide: boolean) => void] {
  const module = useCurrentModule().id;
  const [hide, setHide] = useState<boolean>(() => readPrefs(module).hideCompleted);
  const set = useCallback((v: boolean) => {
    setHide(v);
    writePrefs({ hideCompleted: v }, module);
  }, [module]);
  return [hide, set];
}
