import { useCallback, useSyncExternalStore } from "react";
import { readScale, subscribeScale, writeScale, type UiScale } from "./scale";

/** `[scale, setScale]` for the UI scale (percent; Settings > General > Display). */
export function useUiScale(): [UiScale, (scale: UiScale) => void] {
  const scale = useSyncExternalStore(subscribeScale, readScale, () => 100 as UiScale);
  const set = useCallback((next: UiScale) => writeScale(next), []);
  return [scale, set];
}
