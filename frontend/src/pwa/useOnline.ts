import { useSyncExternalStore } from "react";

/**
 * `navigator.onLine` only knows about the network interface, not whether the server answers
 * (captive portal, server down, some emulated-offline cases). A network-level request failure
 * therefore also marks the app "unreachable" until the next `online` event or successful sync.
 */
let unreachable = false;
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((l) => l());

export function setUnreachable(value: boolean) {
  if (unreachable === value) return;
  unreachable = value;
  notify();
}

function subscribe(cb: () => void) {
  const onOnline = () => setUnreachable(false);
  listeners.add(cb);
  window.addEventListener("online", cb);
  window.addEventListener("online", onOnline);
  window.addEventListener("offline", cb);
  return () => {
    listeners.delete(cb);
    window.removeEventListener("online", cb);
    window.removeEventListener("online", onOnline);
    window.removeEventListener("offline", cb);
  };
}

/** Non-reactive form of `useOnline`, for code that runs outside React (prefetching). */
export const isOnline = () => navigator.onLine && !unreachable;

/** Whether the app can currently reach the server (browser online and no recent network failure). */
export function useOnline(): boolean {
  return useSyncExternalStore(
    subscribe,
    isOnline,
    () => true,
  );
}
