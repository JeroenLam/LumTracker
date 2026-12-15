import { useQuery } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";
import { useCurrentModule } from "@/modules/useCurrentModule";

export type Feed = Schema["FeedOut"];
export type FeedGroup = Schema["FeedGroupOut"];

export function useCalendar(range: { start: string; end: string }) {
  const module = useCurrentModule().id;
  return useQuery({
    queryKey: ["calendar", module, range],
    queryFn: async () => unwrap(await api.GET("/api/calendar", { params: { query: { ...range, module } } })),
  });
}

export function useNewFeed(since: string, enabled = true) {
  const module = useCurrentModule().id;
  return useQuery({
    queryKey: ["feed", "new", module, since],
    queryFn: async () => unwrap(await api.GET("/api/feed/new", { params: { query: { since, limit: 50, module } } })),
    enabled,
  });
}
