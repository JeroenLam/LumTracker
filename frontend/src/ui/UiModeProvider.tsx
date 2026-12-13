import { useCallback, useLayoutEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { UiModeContext, type UiModeValue } from "./context";
import { detectMode, subscribeDetection } from "./detect";
import { readUiModeSetting, writeUiModeSetting, type UiModeSetting } from "./prefs";

/**
 * Resolves the Auto / Mobile / Desktop setting to the layout in use. The setting starts from the
 * `lumtracker_ui` cookie (so the first paint is right); `UiModeSync` replaces it with the server
 * value once preferences have loaded.
 */
export function UiModeProvider({ children }: { children: ReactNode }) {
  const [setting, setSettingState] = useState<UiModeSetting>(readUiModeSetting);
  const detected = useSyncExternalStore(subscribeDetection, detectMode, () => "desktop" as const);
  const mode = setting === "auto" ? detected : setting;

  const setSetting = useCallback((next: UiModeSetting) => {
    writeUiModeSetting(next);
    setSettingState(next);
  }, []);

  // Lets CSS (and tests) see the layout in use.
  useLayoutEffect(() => {
    document.documentElement.dataset.uiMode = mode;
  }, [mode]);

  const value = useMemo<UiModeValue>(
    () => ({ setting, mode, detected, setSetting }),
    [setting, mode, detected, setSetting],
  );
  return <UiModeContext.Provider value={value}>{children}</UiModeContext.Provider>;
}
