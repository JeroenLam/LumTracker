import { useSyncExternalStore } from "react";

/**
 * Where `/` opens: the last module's home (the default, as before modules existed) or the hub
 * (one card per module). Like the last module, it is a per-browser UI preference.
 */
export type StartPage = "last" | "hub";

export const START_PAGE_KEY = "lumtracker_start_page";

const listeners = new Set<() => void>();

export function readStartPage(): StartPage {
  try {
    return window.localStorage.getItem(START_PAGE_KEY) === "hub" ? "hub" : "last";
  } catch {
    return "last";
  }
}

export function writeStartPage(value: StartPage): void {
  try {
    window.localStorage.setItem(START_PAGE_KEY, value);
  } catch {
    /* storage blocked: the choice applies to this visit only */
  }
  for (const cb of [...listeners]) cb();
}

function subscribe(cb: () => void): () => void {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

/** The saved start page; re-renders when it is changed in another component. */
export function useStartPage(): StartPage {
  return useSyncExternalStore(subscribe, readStartPage, () => "last" as StartPage);
}
