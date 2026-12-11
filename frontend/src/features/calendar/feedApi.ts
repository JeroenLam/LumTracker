import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type FeedStatus = Schema["FeedStatus"];
export type FeedCreated = Schema["FeedCreated"];

const KEY = ["calendar", "feed"] as const;

export function useFeedStatus() {
  return useQuery({ queryKey: KEY, queryFn: async () => unwrap(await api.GET("/api/calendar/feed")) });
}

/** Create the feed token, or rotate it (the previous URL stops working). */
export function useRotateFeed() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/calendar/feed")),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

export function useRevokeFeed() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => unwrap(await api.DELETE("/api/calendar/feed")),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

/** Absolute, subscribable URL for a feed path returned by the backend. */
export const feedUrl = (path: string) => new URL(path, window.location.origin).toString();
