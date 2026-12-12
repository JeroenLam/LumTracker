import { useCallback, useState } from "react";
import { readPrefs, writePrefs, type SortDir } from "./prefs";
import type { SortKey } from "./statuses";

export interface SavedSort {
  sort: SortKey;
  dir: SortDir;
}

/** The saved sort key and direction, remembered in the library settings cookie. */
export function useSortPref(): [SavedSort, (s: SavedSort) => void] {
  const [saved, setSaved] = useState<SavedSort>(() => {
    const { sort, dir } = readPrefs();
    return { sort, dir };
  });
  const set = useCallback((s: SavedSort) => {
    setSaved(s);
    writePrefs(s);
  }, []);
  return [saved, set];
}
