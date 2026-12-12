import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AUTH_KEY } from "@/auth/useAuth";
import { CACHE_KEY, restoreQueryCache, startPersisting } from "./persist";

const auth = (id: number | null) => ({
  mode: "local",
  setup_required: false,
  authenticated: id !== null,
  user:
    id === null
      ? null
      : {
          id,
          username: "u",
          is_admin: false,
          is_active: true,
          has_password: true,
        },
});

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("query cache persistence", () => {
  it("writes only the library and auth queries, tagged with the user", () => {
    const qc = new QueryClient();
    const stop = startPersisting(qc);
    qc.setQueryData(AUTH_KEY, auth(7));
    qc.setQueryData(["library", "list", {}], { items: [1] });
    qc.setQueryData(["integrations"], { secret: "no" });
    vi.advanceTimersByTime(600);
    const blob = JSON.parse(localStorage.getItem(CACHE_KEY)!);
    expect(blob.userId).toBe(7);
    const keys = blob.state.queries.map(
      (q: { queryKey: unknown[] }) => q.queryKey[0],
    );
    expect(keys.sort()).toEqual(["auth", "library"]);
    stop();
  });

  it("restores into a fresh client", () => {
    const a = new QueryClient();
    const stop = startPersisting(a);
    a.setQueryData(AUTH_KEY, auth(7));
    a.setQueryData(["library", "list", {}], { items: [1] });
    vi.advanceTimersByTime(600);
    stop();
    const b = new QueryClient();
    expect(restoreQueryCache(b)).toBe(7);
    expect(b.getQueryData(["library", "list", {}])).toEqual({ items: [1] });
  });

  it("purges restored data when the server reports a different user", () => {
    localStorage.setItem(
      CACHE_KEY,
      JSON.stringify({
        userId: 7,
        savedAt: Date.now(),
        state: { mutations: [], queries: [] },
      }),
    );
    const qc = new QueryClient();
    const restoredFor = restoreQueryCache(qc);
    qc.setQueryData(["library", "list", {}], { items: ["alice"] });
    startPersisting(qc, restoredFor);
    qc.setQueryData(AUTH_KEY, auth(8)); // someone else signed in
    expect(qc.getQueryData(["library", "list", {}])).toBeUndefined();
    expect(localStorage.getItem(CACHE_KEY)).toBeNull();
  });

  it("removes the blob when the session is gone", () => {
    const qc = new QueryClient();
    startPersisting(qc);
    qc.setQueryData(AUTH_KEY, auth(7));
    qc.setQueryData(["library", "list", {}], { items: [1] });
    vi.advanceTimersByTime(600);
    expect(localStorage.getItem(CACHE_KEY)).not.toBeNull();
    qc.setQueryData(AUTH_KEY, auth(null));
    expect(localStorage.getItem(CACHE_KEY)).toBeNull();
  });

  it("ignores expired or corrupt blobs", () => {
    localStorage.setItem(
      CACHE_KEY,
      JSON.stringify({ userId: 1, savedAt: 0, state: {} }),
    );
    expect(restoreQueryCache(new QueryClient())).toBeNull();
    expect(localStorage.getItem(CACHE_KEY)).toBeNull();
    localStorage.setItem(CACHE_KEY, "garbage");
    expect(restoreQueryCache(new QueryClient())).toBeNull();
  });
});
