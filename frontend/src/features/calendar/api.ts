import { useQuery } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type Feed = Schema["FeedOut"];
export type FeedGroup = Schema["FeedGroupOut"];

export function useCalendar(range: { start: string; end: string }) {
  return useQuery({
    queryKey: ["calendar", range],
    queryFn: async () => unwrap(await api.GET("/api/calendar", { params: { query: range } })),
  });
}

export function useNewFeed(since: string, enabled = true) {
  return useQuery({
    queryKey: ["feed", "new", since],
    queryFn: async () => unwrap(await api.GET("/api/feed/new", { params: { query: { since, limit: 50 } } })),
    enabled,
  });
}
