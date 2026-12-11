import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type Connector = Schema["ConnectorOut"];
export type ConfigField = Schema["ConfigField"];
export type Instance = Schema["InstanceOut"];
export type InstanceCreate = Schema["InstanceCreate"];
export type InstanceUpdate = Schema["InstanceUpdate"];
export type SyncLog = Schema["SyncLogOut"];

const INSTANCES = ["integrations", "instances"] as const;

export function useConnectors() {
  return useQuery({
    queryKey: ["integrations", "connectors"],
    queryFn: async () => unwrap(await api.GET("/api/integrations")),
  });
}

/** Instances; polls while any run is in progress so the status updates on its own. */
export function useInstances() {
  return useQuery({
    queryKey: INSTANCES,
    queryFn: async () => unwrap(await api.GET("/api/integrations/instances")),
    refetchInterval: (query) =>
      query.state.data?.some((i) => i.running || i.last_status === "running") ? 1500 : false,
  });
}

function useInvalidate() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ["integrations"] });
}

export function useCreateInstance() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async (body: InstanceCreate) =>
      unwrap(await api.POST("/api/integrations/instances", { body })),
    onSuccess: invalidate,
  });
}

export function useUpdateInstance() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async ({ id, body }: { id: number; body: InstanceUpdate }) =>
      unwrap(
        await api.PATCH("/api/integrations/instances/{instance_id}", {
          params: { path: { instance_id: id } },
          body,
        }),
      ),
    onSuccess: invalidate,
  });
}

export function useDeleteInstance() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async (id: number) => {
      unwrap(
        await api.DELETE("/api/integrations/instances/{instance_id}", {
          params: { path: { instance_id: id } },
        }),
      );
    },
    onSuccess: invalidate,
  });
}

export function useTestInstance() {
  return useMutation({
    mutationFn: async (id: number) =>
      unwrap(
        await api.POST("/api/integrations/instances/{instance_id}/test", {
          params: { path: { instance_id: id } },
        }),
      ),
  });
}

export function useRunInstance() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async (id: number) =>
      unwrap(
        await api.POST("/api/integrations/instances/{instance_id}/run", {
          params: { path: { instance_id: id } },
        }),
      ),
    onSuccess: invalidate,
  });
}

export function useRotateWebhookSecret() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async (id: number) =>
      unwrap(
        await api.POST("/api/integrations/instances/{instance_id}/webhook-secret", {
          params: { path: { instance_id: id } },
        }),
      ),
    onSuccess: invalidate,
  });
}

export function useLogs(id: number, enabled: boolean, running: boolean) {
  return useQuery({
    queryKey: ["integrations", "logs", id],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/integrations/instances/{instance_id}/logs", {
          params: { path: { instance_id: id }, query: { limit: 20 } },
        }),
      ),
    enabled,
    refetchInterval: running ? 1500 : false,
  });
}

export type MediaIntegration = Schema["MediaIntegrationOut"];

/** What each enabled integration (Jellyfin, Sonarr, ...) says about one media item. */
export function useMediaIntegrations(mediaId: number) {
  return useQuery({
    queryKey: ["media", mediaId, "integrations"],
    queryFn: async () =>
      unwrap(
        await api.GET("/api/media/{media_id}/integrations", {
          params: { path: { media_id: mediaId } },
        }),
      ),
    enabled: Number.isInteger(mediaId) && mediaId > 0,
    // Informational and slow to produce: never retry or refetch aggressively.
    retry: false,
    staleTime: 60_000,
  });
}
