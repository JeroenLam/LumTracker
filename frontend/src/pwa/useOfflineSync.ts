import { useQueryClient } from "@tanstack/react-query";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { api, unwrap } from "@/api/client";
import { useAuthStatus } from "@/auth/useAuth";
import {
  dropOthers,
  flushQueue,
  getQueue,
  pendingFor,
  subscribeQueue,
  type QueuedIncrement,
} from "./offlineQueue";
import { setUnreachable, useOnline } from "./useOnline";

const RETRY_MS = 15_000;

export async function sendIncrement(op: QueuedIncrement) {
  unwrap(
    await api.PATCH("/api/library/{entry_id}", {
      params: { path: { entry_id: op.entryId } },
      body: { progress: op.to },
    }),
  );
}

/**
 * Replays queued +1 changes when the connection is back (and retries while any remain), then
 * refreshes the library. Rejected changes are surfaced as dismissible notices.
 */
export function useOfflineSync() {
  const qc = useQueryClient();
  const online = useOnline();
  const userId = useAuthStatus().data?.user?.id;
  const queue = useSyncExternalStore(subscribeQueue, getQueue);
  const pending = pendingFor(userId).length;
  const [notices, setNotices] = useState<string[]>([]);

  const sync = useCallback(async () => {
    if (userId === undefined) return;
    dropOthers(userId);
    const { synced, dropped, stopped } = await flushQueue(
      userId,
      sendIncrement,
    );
    if (!stopped && (synced.length || dropped.length)) setUnreachable(false); // the server answered
    if (dropped.length) {
      setNotices((n) => [
        ...n,
        ...dropped.map(
          (d) =>
            `Could not sync "${d.op.title}" (+1): ${d.message}. The change was discarded.`,
        ),
      ]);
    }
    if (synced.length || dropped.length)
      await qc.invalidateQueries({ queryKey: ["library"] });
  }, [qc, userId]);

  // Replay on mount and on every reconnect; after a reconnect also refresh server data
  // (automatic refetch-on-reconnect is off so it cannot race the replay and flicker values).
  const wasOffline = useRef(false);
  useEffect(() => {
    if (!online) {
      wasOffline.current = true;
      return;
    }
    // sync() only sets state after awaiting the network, never synchronously.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void sync().then(() => {
      if (wasOffline.current) {
        wasOffline.current = false;
        void qc.invalidateQueries();
      }
    });
  }, [online, sync, qc]);

  // Keep retrying while something is still queued (server/network flapping).
  useEffect(() => {
    if (!navigator.onLine || pending === 0 || queue.length === 0) return;
    const t = setInterval(() => void sync(), RETRY_MS);
    return () => clearInterval(t);
  }, [pending, queue.length, sync]);

  const dismiss = useCallback(
    (i: number) => setNotices((n) => n.filter((_, j) => j !== i)),
    [],
  );
  return { online, pending, notices, dismiss };
}
