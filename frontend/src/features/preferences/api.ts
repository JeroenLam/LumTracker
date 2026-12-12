import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type Preferences = Schema["PreferencesOut"];
export type TitleLanguage = Preferences["title_language"];

const KEY = ["preferences"] as const;

export function usePreferences() {
  return useQuery({
    queryKey: KEY,
    queryFn: async () => unwrap(await api.GET("/api/me/preferences")),
  });
}

/**
 * Save the title language. Optimistic (the select moves at once) and rolled back on failure.
 * Every title the server renders depends on it, so a successful save invalidates *all* cached
 * queries; whatever is on screen refetches in the new language.
 */
export function useSetTitleLanguage() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (title_language: TitleLanguage) =>
      unwrap(await api.PATCH("/api/me/preferences", { body: { title_language } })),
    onMutate: async (title_language) => {
      await client.cancelQueries({ queryKey: KEY });
      const previous = client.getQueryData<Preferences>(KEY);
      client.setQueryData<Preferences>(KEY, { ...previous, title_language });
      return { previous };
    },
    onError: (_error, _vars, context) => {
      if (context?.previous) client.setQueryData(KEY, context.previous);
    },
    onSettled: (_data, error) => {
      if (error) void client.invalidateQueries({ queryKey: KEY });
      else void client.invalidateQueries();
    },
  });
}
