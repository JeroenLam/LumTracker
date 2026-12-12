import { ApiError } from "@/api/client";

/**
 * Offline queue for quick "+1" progress increments.
 *
 * Each operation stores the *absolute* target progress (`to`), not a delta, so replaying it
 * twice (e.g. the response of the first attempt was lost) is harmless. Operations are replayed
 * strictly in the order they were queued. Storage is localStorage; nothing here is sent to the
 * service worker.
 */
export interface QueuedIncrement {
  id: string;
  userId: number;
  entryId: number;
  /** Title, only so a rejected change can be reported to the user. */
  title: string;
  to: number;
  queuedAt: number;
}

export interface Dropped {
  op: QueuedIncrement;
  message: string;
}

export interface FlushResult {
  synced: QueuedIncrement[];
  dropped: Dropped[];
  /** True when replay stopped early (network down / server error); the rest stays queued. */
  stopped: boolean;
}

export const QUEUE_KEY = "lumtracker.offlineQueue.v1";

const listeners = new Set<() => void>();
let snapshot: QueuedIncrement[] | null = null;

function read(): QueuedIncrement[] {
  if (snapshot) return snapshot;
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(QUEUE_KEY) ?? "[]");
    snapshot = Array.isArray(parsed) ? (parsed as QueuedIncrement[]) : [];
  } catch {
    snapshot = [];
  }
  return snapshot;
}

function write(ops: QueuedIncrement[]) {
  snapshot = ops;
  try {
    if (ops.length) localStorage.setItem(QUEUE_KEY, JSON.stringify(ops));
    else localStorage.removeItem(QUEUE_KEY);
  } catch {
    // Storage full/unavailable: the in-memory queue still works for this tab.
  }
  listeners.forEach((l) => l());
}

export function subscribeQueue(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Stable snapshot for `useSyncExternalStore`. */
export function getQueue(): QueuedIncrement[] {
  return read();
}

/** Test helper: forget the in-memory copy so the next read hits localStorage. */
export function resetQueueCache() {
  snapshot = null;
}

export function pendingFor(userId: number | undefined): QueuedIncrement[] {
  return userId === undefined ? [] : read().filter((o) => o.userId === userId);
}

/** Queue an increment; returns false when an identical (user, entry, target) op is already queued. */
export function enqueue(op: Omit<QueuedIncrement, "id" | "queuedAt">): boolean {
  const ops = read();
  if (
    ops.some(
      (o) =>
        o.userId === op.userId && o.entryId === op.entryId && o.to === op.to,
    )
  )
    return false;
  write([...ops, { ...op, id: crypto.randomUUID(), queuedAt: Date.now() }]);
  return true;
}

export function clearQueue() {
  write([]);
}

/** Drop everything queued by a user other than `userId` (shared device, switched account). */
export function dropOthers(userId: number) {
  const ops = read();
  if (ops.some((o) => o.userId !== userId))
    write(ops.filter((o) => o.userId === userId));
}

/** A 4xx (except timeout / rate limit) means the server understood and refused: do not retry. */
function isRejection(err: unknown): err is ApiError {
  return (
    err instanceof ApiError &&
    err.status >= 400 &&
    err.status < 500 &&
    err.status !== 408 &&
    err.status !== 429
  );
}

let flushing: Promise<FlushResult> | null = null;

/**
 * Replay `userId`'s queue in order through `send`. Successes and server rejections leave the
 * queue; rejections are reported in `dropped`. Any other failure stops the replay and keeps
 * the remaining operations. Concurrent calls share one run (no duplicate sends).
 */
export function flushQueue(
  userId: number,
  send: (op: QueuedIncrement) => Promise<void>,
): Promise<FlushResult> {
  if (flushing) return flushing;
  flushing = (async () => {
    const result: FlushResult = { synced: [], dropped: [], stopped: false };
    for (const op of read().filter((o) => o.userId === userId)) {
      try {
        await send(op);
        result.synced.push(op);
      } catch (err) {
        if (!isRejection(err)) {
          result.stopped = true;
          break;
        }
        result.dropped.push({ op, message: err.message });
      }
      write(read().filter((o) => o.id !== op.id));
    }
    return result;
  })().finally(() => {
    flushing = null;
  });
  return flushing;
}
