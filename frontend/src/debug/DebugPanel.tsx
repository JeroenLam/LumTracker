import { useEffect, useState, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { subscribeDetection } from "@/ui/detect";
import { useCurrentModule } from "@/modules/useCurrentModule";
import { useModules } from "@/modules/useModules";
import { useUiMode } from "@/ui/useUiMode";
import { debugReport } from "./report";
import { useDebugMode } from "./useDebugMode";

/**
 * A small floating panel with what this browser and the app report, shown while debug mode is on
 * (Settings > General > Display). Useful for layout problems on a real device, in production too.
 */
export function DebugPanel() {
  const [on, setOn] = useDebugMode();
  const { setting, mode, detected } = useUiMode();
  const module = useCurrentModule();
  const { enabledModules } = useModules();
  const [open, setOpen] = useState(true);
  const [copied, setCopied] = useState(false);
  // Re-read the numbers when the window or the touch state changes.
  const [, tick] = useState(0);
  useSyncExternalStore(subscribeDetection, () => 0, () => 0);
  useEffect(() => {
    if (!on) return;
    const bump = () => tick((n) => n + 1);
    window.addEventListener("resize", bump);
    return () => window.removeEventListener("resize", bump);
  }, [on]);
  const version = useQuery({
    queryKey: ["debug-version"],
    enabled: on,
    staleTime: Infinity,
    queryFn: async () => (await api.GET("/api/version")).data?.version ?? "unknown",
  });

  if (!on) return null;
  const lines = debugReport({
    version: version.data ?? "...",
    setting,
    mode,
    detected,
    module: { active: module.id, enabled: enabledModules.map((m) => m.id) },
  });
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false); // clipboard blocked; the text is on screen
    }
  };

  return (
    <aside
      aria-label="Debug information"
      className="fixed bottom-20 left-2 z-40 max-w-[calc(100vw-1rem)] rounded-md border border-amber-400 bg-amber-50 p-2 text-[0.6875rem] leading-snug text-amber-950 shadow-lg md:bottom-2 md:max-w-md dark:border-amber-600 dark:bg-amber-950 dark:text-amber-100"
    >
      <div className="flex items-center gap-2">
        <strong className="flex-1">Debug mode</strong>
        <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="underline">
          {open ? "Hide details" : "Show details"}
        </button>
        <button type="button" onClick={() => void copy()} className="underline">
          {copied ? "Copied" : "Copy"}
        </button>
        <button type="button" onClick={() => setOn(false)} className="underline">
          Turn off
        </button>
      </div>
      {open && (
        <ul className="mt-1 space-y-0.5 break-words">
          {lines.map((l) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      )}
    </aside>
  );
}
