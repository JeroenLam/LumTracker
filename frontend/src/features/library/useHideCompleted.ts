import { useCallback, useState } from "react";
import { readPrefs, writePrefs } from "./prefs";

/** Whether completed entries are left out of the library, remembered in the library settings cookie. */
export function useHideCompleted(): [boolean, (hide: boolean) => void] {
  const [hide, setHide] = useState<boolean>(() => readPrefs().hideCompleted);
  const set = useCallback((v: boolean) => {
    setHide(v);
    writePrefs({ hideCompleted: v });
  }, []);
  return [hide, set];
}
