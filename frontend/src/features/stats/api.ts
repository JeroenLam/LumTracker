import { useQuery } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type Stats = Schema["UserStatsOut"];
export type CountItem = Schema["StatCountOut"];

/** `year` undefined means all time. */
export function useStats(year?: number) {
  return useQuery({
    queryKey: ["stats", year ?? "all"],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/stats", {
          params: { query: year ? { year } : {} },
        }),
      ),
  });
}
