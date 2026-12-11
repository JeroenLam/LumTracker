import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type Source = Schema["UserSourceOut"];
export type SourceTest = Schema["SourceTestOut"];

const KEY = ["sources"] as const;

export function useSources() {
  return useQuery({
    queryKey: KEY,
    queryFn: async () => unwrap(await api.GET("/api/sources")),
  });
}

/** Switch a source on or off for the signed-in user. Optimistic; rolled back on failure. */
export function useSetSource() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ name, enabled }: { name: string; enabled: boolean }) =>
      unwrap(
        await api.PUT("/api/sources/{provider}", {
          params: { path: { provider: name } },
          body: { enabled },
        }),
      ),
    onMutate: async ({ name, enabled }) => {
      await client.cancelQueries({ queryKey: KEY });
      const previous = client.getQueryData<Source[]>(KEY);
      client.setQueryData<Source[]>(KEY, (old) =>
        old?.map((s) =>
          s.name === name
            ? {
                ...s,
                user_enabled: enabled,
                effective_enabled: enabled && s.globally_enabled,
              }
            : s,
        ),
      );
      return { previous };
    },
    onError: (_error, _vars, context) => {
      if (context?.previous) client.setQueryData(KEY, context.previous);
    },
    onSettled: (_data, error) => {
      void client.invalidateQueries({ queryKey: KEY });
      if (!error) {
        // Search and discovery responses depend on the choice.
        void client.invalidateQueries({ queryKey: ["search"] });
        void client.invalidateQueries({ queryKey: ["discover"] });
      }
    },
  });
}

/** Run the connection test for one source; the result lives in the mutation state. */
export function useTestSource() {
  return useMutation({
    mutationFn: async (name: string) =>
      unwrap(
        await api.POST("/api/sources/{provider}/test", {
          params: { path: { provider: name } },
        }),
      ),
  });
}
