import { hashKey, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { useCallback, useEffect, useRef } from "react";
import { isOnline } from "@/pwa/useOnline";

/**
 * Speculative fetching, kept polite: nothing runs offline, with Data Saver, on a 2G link or
 * while the tab is hidden; background work is limited to `MAX_IN_FLIGHT` requests and starts
 * only when the browser is idle; entries that are already fresh are never requested again.
 * Callers pass the same query options the real hook uses, so key and fetcher cannot drift.
 */
export interface PrefetchOptions {
  queryKey: QueryKey;
  queryFn: () => Promise<unknown>;
  staleTime?: number;
  gcTime?: number;
}

const MAX_IN_FLIGHT = 2;

interface NetworkInformation {
  saveData?: boolean;
  effectiveType?: string;
}

/** Whether speculative requests are acceptable right now. */
export function canPrefetch(): boolean {
  if (!isOnline()) return false;
  if (typeof document !== "undefined" && document.visibilityState === "hidden")
    return false;
  const conn = (navigator as Navigator & { connection?: NetworkInformation })
    .connection;
  if (conn?.saveData) return false;
  if (conn?.effectiveType && /(^|-)2g$/.test(conn.effectiveType)) return false;
  return true;
}

const strip = (o: PrefetchOptions): PrefetchOptions => ({
  queryKey: o.queryKey,
  queryFn: o.queryFn,
  staleTime: o.staleTime,
  gcTime: o.gcTime,
});

function isFresh(client: QueryClient, o: PrefetchOptions): boolean {
  const state = client.getQueryState(o.queryKey);
  if (!state) return false;
  if (state.fetchStatus === "fetching") return true; // already on its way
  return (
    state.status === "success" &&
    !state.isInvalidated &&
    Date.now() - state.dataUpdatedAt < (o.staleTime ?? 0)
  );
}

/** Fetch now (the user is pointing at it). Skipped when fresh, in flight or not allowed. */
export function prefetchNow(client: QueryClient, o: PrefetchOptions): void {
  if (!canPrefetch() || isFresh(client, o)) return;
  void client.prefetchQuery(strip(o));
}

const idle = (fn: () => void) => {
  const w = window as Window & {
    requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => void;
  };
  if (w.requestIdleCallback) w.requestIdleCallback(fn, { timeout: 1500 });
  else setTimeout(fn, 50);
};

class Queue {
  private pending = new Map<string, () => Promise<unknown>>();
  private running = 0;
  private armed = false;
  private waitingVisible = false;

  add(hash: string, run: () => Promise<unknown>) {
    if (this.pending.has(hash)) return;
    this.pending.set(hash, run);
    this.arm();
  }

  /** Drop what has not started (the page moved on); requests in flight finish. */
  clear() {
    this.pending.clear();
  }

  private arm() {
    if (this.armed || this.running >= MAX_IN_FLIGHT || !this.pending.size)
      return;
    this.armed = true;
    idle(() => {
      this.armed = false;
      this.drain();
    });
  }

  private drain() {
    if (!this.pending.size) return;
    if (!canPrefetch()) {
      if (document.visibilityState === "hidden") this.resumeWhenVisible();
      else this.pending.clear(); // offline / Data Saver: forget the plan
      return;
    }
    while (this.running < MAX_IN_FLIGHT && this.pending.size) {
      const [hash, run] = this.pending.entries().next().value!;
      this.pending.delete(hash);
      this.running++;
      void run().finally(() => {
        this.running--;
        this.arm();
      });
    }
  }

  private resumeWhenVisible() {
    if (this.waitingVisible) return;
    this.waitingVisible = true;
    document.addEventListener(
      "visibilitychange",
      () => {
        this.waitingVisible = false;
        this.arm();
      },
      { once: true },
    );
  }
}

const queues = new WeakMap<QueryClient, Queue>();
const queueOf = (client: QueryClient) => {
  let q = queues.get(client);
  if (!q) queues.set(client, (q = new Queue()));
  return q;
};

/** Queue a background prefetch (idle time, bounded concurrency, deduplicated). */
export function prefetchSoon(client: QueryClient, o: PrefetchOptions): void {
  if (!canPrefetch() || isFresh(client, o)) return;
  queueOf(client).add(hashKey(o.queryKey), () =>
    client.prefetchQuery(strip(o)),
  );
}

/** Forget queued (not yet started) background prefetches of `client`. */
export const cancelPrefetches = (client: QueryClient) =>
  queues.get(client)?.clear();

/**
 * Event handlers that run `run` when the user shows intent (hover, focus, press, touch) and
 * keeps still for `delay` ms, so scrolling past a list does not fire a request per item.
 */
export function useIntentPrefetch(run: () => void, delay = 120) {
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const latest = useRef(run);
  useEffect(() => {
    latest.current = run;
  });
  const cancel = useCallback(() => {
    clearTimeout(timer.current);
    timer.current = undefined;
  }, []);
  const start = useCallback(() => {
    if (timer.current) return;
    timer.current = setTimeout(() => {
      timer.current = undefined;
      latest.current();
    }, delay);
  }, [delay]);
  useEffect(() => cancel, [cancel]);
  return {
    onPointerEnter: start,
    onFocus: start,
    onTouchStart: start,
    onPointerLeave: cancel,
    onBlur: cancel,
    onTouchMove: cancel,
    onTouchCancel: cancel,
  };
}
