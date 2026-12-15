import { useCallback, useState } from "react";
import type { PageSize } from "./params";
import { readPrefs, writePrefs } from "./prefs";

/** The saved number of entries per library page, remembered in the library settings cookie. */
export function usePageSize(): [PageSize, (n: PageSize) => void] {
  const [size, setSize] = useState<PageSize>(() => readPrefs().pageSize);
  const set = useCallback((n: PageSize) => {
    setSize(n);
    writePrefs({ pageSize: n });
  }, []);
  return [size, set];
}
