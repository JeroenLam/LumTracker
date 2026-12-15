import { useCallback, useSyncExternalStore } from "react";
import { readDebug, subscribeDebug, writeDebug } from "./prefs";

/** `[on, setOn]` for debug mode (Settings > General > Display). */
export function useDebugMode(): [boolean, (on: boolean) => void] {
  const on = useSyncExternalStore(subscribeDebug, readDebug, () => false);
  const set = useCallback((next: boolean) => writeDebug(next), []);
  return [on, set];
}
