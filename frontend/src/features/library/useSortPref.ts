import { useCallback, useState } from "react";
import { useCurrentModule } from "@/modules/useCurrentModule";
import { readPrefs, writePrefs, type SortDir } from "./prefs";
import type { SortKey } from "./statuses";

export interface SavedSort {
  sort: SortKey;
  dir: SortDir;
}

/** The saved sort key and direction, remembered in the library settings cookie. */
export function useSortPref(): [SavedSort, (s: SavedSort) => void] {
  const module = useCurrentModule().id;
  const [saved, setSaved] = useState<SavedSort>(() => {
    const { sort, dir } = readPrefs(module);
    return { sort, dir };
  });
  const set = useCallback((s: SavedSort) => {
    setSaved(s);
    writePrefs(s, module);
  }, [module]);
  return [saved, set];
}
