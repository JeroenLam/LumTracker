import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";
import {
  clearQueue,
  dropOthers,
  enqueue,
  flushQueue,
  getQueue,
  pendingFor,
  QUEUE_KEY,
  resetQueueCache,
  type QueuedIncrement,
} from "./offlineQueue";

const op = (entryId: number, to: number, userId = 1) => ({
  userId,
  entryId,
  to,
  title: `T${entryId}`,
});

beforeEach(() => {
  localStorage.clear();
  resetQueueCache();
});

describe("enqueue", () => {
  it("keeps insertion order and persists to localStorage", () => {
    enqueue(op(1, 4));
    enqueue(op(2, 7));
    enqueue(op(1, 5));
    expect(getQueue().map((o) => [o.entryId, o.to])).toEqual([
      [1, 4],
      [2, 7],
      [1, 5],
    ]);
    resetQueueCache();
    expect(getQueue()).toHaveLength(3); // re-read from storage
    expect(JSON.parse(localStorage.getItem(QUEUE_KEY)!)).toHaveLength(3);
  });

  it("ignores an identical (user, entry, target) operation", () => {
    expect(enqueue(op(1, 4))).toBe(true);
    expect(enqueue(op(1, 4))).toBe(false);
    expect(enqueue(op(1, 4, 2))).toBe(true); // other user is not a duplicate
    expect(getQueue()).toHaveLength(2);
  });

  it("scopes pending operations per user and can drop other users' ones", () => {
    enqueue(op(1, 4, 1));
    enqueue(op(2, 4, 2));
    expect(pendingFor(1)).toHaveLength(1);
    expect(pendingFor(undefined)).toEqual([]);
    dropOthers(1);
    expect(getQueue().map((o) => o.userId)).toEqual([1]);
  });

  it("tolerates corrupt storage", () => {
    localStorage.setItem(QUEUE_KEY, "{nope");
    expect(getQueue()).toEqual([]);
    localStorage.setItem(QUEUE_KEY, '{"a":1}');
    resetQueueCache();
    expect(getQueue()).toEqual([]);
  });
});

describe("flushQueue", () => {
  it("replays in order and empties the queue", async () => {
    enqueue(op(1, 4));
    enqueue(op(2, 7));
    enqueue(op(1, 5));
    const sent: string[] = [];
    const res = await flushQueue(
      1,
      async (o) => void sent.push(`${o.entryId}:${o.to}`),
    );
    expect(sent).toEqual(["1:4", "2:7", "1:5"]);
    expect(res.synced).toHaveLength(3);
    expect(getQueue()).toEqual([]);
    expect(localStorage.getItem(QUEUE_KEY)).toBeNull();
  });

  it("only replays the given user's operations", async () => {
    enqueue(op(1, 4, 1));
    enqueue(op(2, 4, 2));
    const send = vi.fn(async () => {});
    await flushQueue(1, send);
    expect(send).toHaveBeenCalledTimes(1);
    expect(getQueue().map((o) => o.userId)).toEqual([2]);
  });

  it("drops a server-rejected operation with its message and continues", async () => {
    enqueue(op(1, 4));
    enqueue(op(2, 7));
    const send = vi.fn(async (o: QueuedIncrement) => {
      if (o.entryId === 1) throw new ApiError(422, "Progress exceeds total");
    });
    const res = await flushQueue(1, send);
    expect(res.dropped).toHaveLength(1);
    expect(res.dropped[0]!.message).toBe("Progress exceeds total");
    expect(res.dropped[0]!.op.entryId).toBe(1);
    expect(res.synced.map((o) => o.entryId)).toEqual([2]);
    expect(getQueue()).toEqual([]);
  });

  it("stops and keeps the rest on network or server errors", async () => {
    enqueue(op(1, 4));
    enqueue(op(2, 7));
    enqueue(op(3, 9));
    const send = vi.fn(async (o: QueuedIncrement) => {
      if (o.entryId === 2) throw new TypeError("Failed to fetch");
    });
    const res = await flushQueue(1, send);
    expect(res.stopped).toBe(true);
    expect(res.synced.map((o) => o.entryId)).toEqual([1]);
    expect(getQueue().map((o) => o.entryId)).toEqual([2, 3]); // order preserved, nothing lost
    expect(send).toHaveBeenCalledTimes(2);

    // 5xx, 429 and 408 are retried later rather than dropped.
    for (const status of [500, 429, 408]) {
      const r = await flushQueue(1, async () => {
        throw new ApiError(status, "later");
      });
      expect(r.stopped).toBe(true);
      expect(r.dropped).toEqual([]);
    }
    expect(getQueue()).toHaveLength(2);
  });

  it("shares one run between concurrent calls (no duplicate sends)", async () => {
    enqueue(op(1, 4));
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const send = vi.fn(async () => gate);
    const a = flushQueue(1, send);
    const b = flushQueue(1, send);
    expect(b).toBe(a);
    release();
    await a;
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("clearQueue removes everything", () => {
    enqueue(op(1, 4));
    clearQueue();
    expect(getQueue()).toEqual([]);
  });
});
