import { describeEnvironment } from "@/ui/detect";
import { readScale } from "@/ui/scale";

/** The lines shown (and copied) by the debug panel. */
export function debugReport(info: {
  version: string;
  setting: string;
  mode: string;
  detected: string;
  /** The active module and the ones the user has enabled. */
  module?: { active: string; enabled: string[] };
}): string[] {
  const standalone =
    typeof window !== "undefined" &&
    (window.matchMedia?.("(display-mode: standalone)").matches ||
      (navigator as Navigator & { standalone?: boolean }).standalone === true);
  const worker = typeof navigator !== "undefined" && "serviceWorker" in navigator && !!navigator.serviceWorker.controller;
  return [
    `LumTracker ${info.version}`,
    `layout: setting ${info.setting}, auto picks ${info.detected}, in use ${info.mode}`,
    ...(info.module ? [`module: ${info.module.active} (enabled: ${info.module.enabled.join(", ") || "none"})`] : []),
    `${describeEnvironment()}, UI scale ${readScale()}%`,
    `installed app: ${standalone ? "yes" : "no"}, service worker: ${worker ? "active" : "none"}`,
    `user agent: ${typeof navigator === "undefined" ? "" : navigator.userAgent}`,
  ];
}
