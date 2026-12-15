import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";
import type { UiModeSetting } from "@/ui/prefs";
import { useUiMode } from "@/ui/useUiMode";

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
      client.setQueryData<Preferences>(KEY, (old) => (old ? { ...old, title_language } : old));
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

/**
 * Save the layout mode (Auto / Mobile / Desktop). The layout and the `lumtracker_ui` cookie
 * change at once; a failed save rolls both back.
 */
export function useSetUiMode() {
  const client = useQueryClient();
  const { setting, setSetting } = useUiMode();
  return useMutation({
    mutationFn: async (ui_mode: UiModeSetting) =>
      unwrap(await api.PATCH("/api/me/preferences", { body: { ui_mode } })),
    onMutate: async (ui_mode) => {
      await client.cancelQueries({ queryKey: KEY });
      const previous = client.getQueryData<Preferences>(KEY);
      client.setQueryData<Preferences>(KEY, (old) => (old ? { ...old, ui_mode } : old));
      setSetting(ui_mode);
      return { previous, previousSetting: setting };
    },
    onError: (_error, _vars, context) => {
      if (context?.previous) client.setQueryData(KEY, context.previous);
      if (context) setSetting(context.previousSetting);
    },
    onSettled: (_data, error) => {
      if (error) void client.invalidateQueries({ queryKey: KEY });
    },
  });
}

/** Hide or show modules (the full list of hidden module ids); refreshes `/api/modules`. */
export function useSetHiddenModules() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (hidden_modules: string[]) =>
      unwrap(await api.PATCH("/api/me/preferences", { body: { hidden_modules } })),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: KEY });
      void client.invalidateQueries({ queryKey: ["modules"] });
    },
  });
}
