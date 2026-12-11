import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type Rule = Schema["RuleOut"];
export type RuleCreate = Schema["RuleCreate"];
export type RuleUpdate = Schema["RuleUpdate"];

const KEY = ["automation", "rules"] as const;

export function useRules() {
  return useQuery({
    queryKey: KEY,
    queryFn: async () => unwrap(await api.GET("/api/automation/rules")),
  });
}

function useInvalidate() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: KEY });
}

export function useCreateRule() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async (body: RuleCreate) => unwrap(await api.POST("/api/automation/rules", { body })),
    onSuccess: invalidate,
  });
}

export function useUpdateRule() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async ({ id, body }: { id: number; body: RuleUpdate }) =>
      unwrap(
        await api.PATCH("/api/automation/rules/{rule_id}", {
          params: { path: { rule_id: id } },
          body,
        }),
      ),
    onSuccess: invalidate,
  });
}

export function useDeleteRule() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async (id: number) => {
      unwrap(
        await api.DELETE("/api/automation/rules/{rule_id}", {
          params: { path: { rule_id: id } },
        }),
      );
    },
    onSuccess: invalidate,
  });
}
