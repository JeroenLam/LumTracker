import { useQuery } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type Wrapped = Schema["WrappedOut"];
export type CategoryWrapped = Schema["CategoryWrappedOut"];
export type ActivityCategory = Schema["ActivityCategory"];

/** One year of the user's activity. `year` undefined asks the API for the current UTC year. */
export function useWrapped(year?: number) {
  return useQuery({
    queryKey: ["wrapped", year ?? "current"],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/wrapped", {
          params: { query: year ? { year } : {} },
        }),
      ),
  });
}
