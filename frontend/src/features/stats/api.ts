import { useQuery } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type Stats = Schema["UserStatsOut"];
export type CountItem = Schema["StatCountOut"];

export type Category = Schema["StatCategoryOut"];

/** `year` undefined means all time, `type` undefined all media types. */
export function useStats(year?: number, type?: string) {
  return useQuery({
    queryKey: ["stats", year ?? "all", type ?? "all"],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/stats", {
          params: {
            query: {
              ...(year ? { year } : {}),
              ...(type ? { type: type as Category["media_type"] } : {}),
            },
          },
        }),
      ),
  });
}
