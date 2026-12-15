/**
 * Debug mode is a per-browser switch (it describes *this* device's screen and browser, so it is
 * not synced between devices). It lives in localStorage and notifies subscribers in the same tab.
 */
export const DEBUG_KEY = "lumtracker_debug";
const EVENT = "lumtracker:debug";

export function readDebug(): boolean {
  try {
    return window.localStorage.getItem(DEBUG_KEY) === "1";
  } catch {
    return false; // storage blocked (private mode): debug stays off
  }
}

export function writeDebug(on: boolean): void {
  try {
    if (on) window.localStorage.setItem(DEBUG_KEY, "1");
    else window.localStorage.removeItem(DEBUG_KEY);
  } catch {
    // nothing to persist to; the toggle simply will not stick
  }
  window.dispatchEvent(new Event(EVENT));
}

/** Subscribe to changes made in this tab or in another tab. */
export function subscribeDebug(onChange: () => void): () => void {
  const onStorage = (e: StorageEvent) => {
    if (e.key === DEBUG_KEY || e.key === null) onChange();
  };
  window.addEventListener(EVENT, onChange);
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener(EVENT, onChange);
    window.removeEventListener("storage", onStorage);
  };
}
