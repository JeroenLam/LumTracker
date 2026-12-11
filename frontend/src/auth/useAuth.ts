import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import type { Schema } from "@/api/client";
import { clearQueue } from "@/pwa/offlineQueue";
import { clearPersistedCache } from "@/pwa/persist";

export type AuthStatus = Schema["StatusOut"];
export type UserOut = Schema["UserOut"];

export const AUTH_KEY = ["auth", "status"] as const;

/** Who is signed in (or whether first-run setup is needed). Never cached stale for long. */
export function useAuthStatus() {
  return useQuery({
    queryKey: AUTH_KEY,
    queryFn: async () => unwrap(await api.GET("/api/auth/status")),
    staleTime: 30_000,
    retry: false,
  });
}

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { username: string; password: string }) =>
      unwrap(await api.POST("/api/auth/login", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: AUTH_KEY }),
  });
}

export function useSetup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { username: string; password: string; setup_token?: string | null }) =>
      unwrap(await api.POST("/api/auth/setup", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: AUTH_KEY }),
  });
}

export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/auth/logout")),
    onSettled: () => {
      // Nothing of this user may outlive the session: persisted library cache, queued changes.
      clearPersistedCache();
      clearQueue();
      // Drop every cached per-user result (keep the auth query so it refetches in place).
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== AUTH_KEY[0] });
      return qc.invalidateQueries({ queryKey: AUTH_KEY });
    },
  });
}
