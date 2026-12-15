import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useMemo } from "react";
import { mediaTypesOfModule } from "@/modules/registry";
import {
  cancelPrefetches,
  prefetchNow,
  prefetchSoon,
} from "@/api/prefetch";
import type { Schema } from "@/api/client";
import type { LibraryParams } from "./params";
import { listQuery } from "./queries";
import { STATUSES } from "./statuses";

type Stats = Schema["StatsOut"];

/** Prefetch the listing for `p` right away (pointer / focus / touch on a tab or chip). */
export const prefetchList = (client: QueryClient, p: LibraryParams) =>
  prefetchNow(client, listQuery({ ...p, page: 1 }));

/**
 * The listings a user is likely to open next from `p`: the other status tabs, the other
 * media-type chips and the next page, all with the current grouping, sort and filters. Tabs
 * and chips the stats show to be empty are left out.
 */
export function neighbours(
  p: LibraryParams,
  counts: { total?: number; byStatus?: Record<string, number>; byType?: Record<string, number> },
  hasMore: boolean,
): LibraryParams[] {
  const out: LibraryParams[] = [];
  // Before the stats arrive nothing is known (try everything); after, a missing count is zero.
  const known = (n: number | undefined, table?: object) =>
    table === undefined && n === undefined ? true : (n ?? 0) > 0;
  if (known(counts.total)) {
    for (const s of ["", ...STATUSES.map((x) => x.id)] as const) {
      const n = s === "" ? counts.total : counts.byStatus?.[s];
      if (s !== p.status && known(n, s === "" ? undefined : counts.byStatus))
        out.push({ ...p, status: s, page: 1 });
    }
    if (hasMore) out.push({ ...p, page: p.page + 1 });
    for (const t of ["", ...mediaTypesOfModule(p.module).map((x) => x.id)]) {
      const n = t === "" ? counts.total : counts.byType?.[t];
      if (t !== p.type && known(n, t === "" ? undefined : counts.byType))
        out.push({ ...p, type: t, page: 1 });
    }
  }
  return out;
}

/**
 * Once the listing for `p` has loaded (`ready`), warm the cache for its neighbours in idle
 * time. Re-plans when the view, the tab counts or the connection change; plans nothing
 * while offline, with Data Saver or in a hidden tab (see `canPrefetch`).
 */
export function usePrefetchNeighbours(
  p: LibraryParams,
  ready: boolean,
  total: number | undefined,
  stats: Stats | undefined,
  online: boolean,
) {
  const client = useQueryClient();
  const countsSig = stats
    ? JSON.stringify([stats.total, stats.by_status, stats.by_type])
    : "";
  const view = JSON.stringify(listQuery(p).queryKey);
  const hasMore = total !== undefined && p.page * p.pageSize < total;
  const counts = useMemo(
    () => (countsSig ? { total: stats?.total, byStatus: stats?.by_status, byType: stats?.by_type } : {}),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [countsSig],
  );
  useEffect(() => {
    if (!ready || !online) return;
    for (const n of neighbours(p, counts, hasMore))
      prefetchSoon(client, listQuery(n));
    return () => cancelPrefetches(client);
    // `p` is fully described by `view`; counts by `countsSig`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, ready, online, view, counts, hasMore]);
}
