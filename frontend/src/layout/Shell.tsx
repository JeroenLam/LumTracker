import { DebugPanel } from "@/debug/DebugPanel";
import { UiModeSync } from "@/ui/UiModeSync";
import { useUiMode } from "@/ui/useUiMode";
import { DesktopShell } from "./DesktopShell";
import { MobileShell } from "./MobileShell";

/** App chrome. The layout (sidebar or bottom tab bar) follows the resolved UI mode. */
export function Shell() {
  const { mode } = useUiMode();
  return (
    <>
      <UiModeSync />
      <DebugPanel />
      {mode === "mobile" ? <MobileShell /> : <DesktopShell />}
    </>
  );
}
