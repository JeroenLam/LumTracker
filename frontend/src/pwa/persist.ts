import {
  dehydrate,
  hydrate,
  type Query,
  type QueryClient,
} from "@tanstack/react-query";
import { AUTH_KEY, type AuthStatus } from "@/auth/useAuth";

/**
 * Persist the last-loaded library (and who is signed in) so it can be shown read-only offline.
 * One blob in localStorage, tagged with the user id; only successful `library` queries and the
 * auth status are written. Removed on sign-out and whenever the signed-in user changes.
 */
export const CACHE_KEY = "lumtracker.queryCache.v1";
const MAX_AGE_MS = 14 * 24 * 3600 * 1000;
const WRITE_DELAY_MS = 500;
/**
 * Budget for the serialized blob (UTF-16 chars; localStorage allows ~5M). Prefetching fills the
 * cache with many listings, so when over budget the least recently fetched ones are dropped.
 */
export const MAX_BLOB_CHARS = 2_000_000;

interface Blob {
  userId: number;
  savedAt: number;
  state: ReturnType<typeof dehydrate>;
}

const persistable = (q: Query) =>
  q.state.status === "success" &&
  (q.queryKey[0] === "library" || q.queryKey[0] === AUTH_KEY[0]);

/** Keep the auth status and the freshest queries that fit in `budget` characters. */
export function capState(
  state: ReturnType<typeof dehydrate>,
  budget = MAX_BLOB_CHARS,
): ReturnType<typeof dehydrate> {
  const sized = state.queries.map((q) => ({ q, size: JSON.stringify(q).length }));
  let used = 0;
  const keep = new Set<unknown>();
  const byFreshness = [...sized].sort(
    (a, b) =>
      Number(b.q.queryKey[0] === AUTH_KEY[0]) -
        Number(a.q.queryKey[0] === AUTH_KEY[0]) ||
      b.q.state.dataUpdatedAt - a.q.state.dataUpdatedAt,
  );
  for (const { q, size } of byFreshness) {
    if (q.queryKey[0] !== AUTH_KEY[0] && used + size > budget) continue;
    used += size;
    keep.add(q);
  }
  return { ...state, queries: state.queries.filter((q) => keep.has(q)) };
}

export function clearPersistedCache() {
  try {
    localStorage.removeItem(CACHE_KEY);
  } catch {
    /* ignore */
  }
}

function userIdOf(client: QueryClient): number | null {
  return client.getQueryData<AuthStatus>(AUTH_KEY)?.user?.id ?? null;
}

/** Load the persisted cache into `client`; returns the user id it belonged to (or null). */
export function restoreQueryCache(client: QueryClient): number | null {
  try {
    const raw = localStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const blob = JSON.parse(raw) as Blob;
    if (
      typeof blob.userId !== "number" ||
      Date.now() - blob.savedAt > MAX_AGE_MS
    ) {
      clearPersistedCache();
      return null;
    }
    hydrate(client, blob.state);
    return blob.userId;
  } catch {
    clearPersistedCache();
    return null;
  }
}

/**
 * Keep the persisted blob in sync with the query cache. `restoredFor` is the user the blob was
 * restored for: if the server then reports someone else (or nobody), the restored data is purged.
 * Returns an unsubscribe function.
 */
export function startPersisting(
  client: QueryClient,
  restoredFor: number | null = null,
): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let verifiedAgainst = restoredFor;

  const write = () => {
    timer = undefined;
    const userId = userIdOf(client);
    if (userId === null) return;
    try {
      const blob: Blob = {
        userId,
        savedAt: Date.now(),
        state: capState(
          dehydrate(client, { shouldDehydrateQuery: persistable }),
        ),
      };
      localStorage.setItem(CACHE_KEY, JSON.stringify(blob));
    } catch {
      // Quota exceeded or storage disabled: offline reading just won't be available.
    }
  };

  const unsubscribe = client.getQueryCache().subscribe((event) => {
    if (event.type !== "updated" || event.action.type !== "success") return;
    if (event.query.queryKey[0] === AUTH_KEY[0]) {
      const current = userIdOf(client);
      if (verifiedAgainst !== null && current !== verifiedAgainst) {
        // The session belongs to someone else now (or ended): never show the old user's data.
        client.removeQueries({
          predicate: (q) => q.queryKey[0] !== AUTH_KEY[0],
        });
        clearPersistedCache();
      }
      verifiedAgainst = null;
      if (current === null) {
        clearPersistedCache();
        return;
      }
    }
    if (!persistable(event.query)) return;
    timer ??= setTimeout(write, WRITE_DELAY_MS);
  });

  return () => {
    unsubscribe();
    if (timer) clearTimeout(timer);
  };
}
