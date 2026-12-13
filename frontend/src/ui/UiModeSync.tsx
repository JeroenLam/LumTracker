import { useEffect } from "react";
import { usePreferences } from "@/features/preferences/api";
import { useUiMode } from "./useUiMode";

/**
 * Once the signed-in user's preferences are known, the server value wins over the cookie and the
 * cookie is rewritten to match (so another device's choice reaches this one). Runs only when the
 * server value changes, so a local choice is never overwritten by an older response.
 */
export function UiModeSync() {
  const server = usePreferences().data?.ui_mode;
  const { setSetting } = useUiMode();
  useEffect(() => {
    if (server) setSetting(server);
  }, [server, setSetting]);
  return null;
}
