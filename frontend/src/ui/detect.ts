import type { UiMode } from "./prefs";

/** Narrower than Tailwind's `md` breakpoint. */
export const NARROW_QUERY = "(max-width: 767.98px)";
/** A touch-first device: the primary pointer is coarse and nothing can hover. */
export const TOUCH_QUERY = "(pointer: coarse) and (hover: none)";

const QUERIES = [NARROW_QUERY, TOUCH_QUERY] as const;

/** What Auto picks: mobile when the viewport is narrow or the device is touch-first. */
export function detectMode(): UiMode {
  if (typeof window === "undefined" || !window.matchMedia) return "desktop";
  return QUERIES.some((q) => window.matchMedia(q).matches) ? "mobile" : "desktop";
}

/** Subscribe to changes of either query (resize, rotation, a keyboard being attached). */
export function subscribeDetection(onChange: () => void): () => void {
  const lists = QUERIES.map((q) => window.matchMedia(q));
  for (const l of lists) l.addEventListener("change", onChange);
  return () => {
    for (const l of lists) l.removeEventListener("change", onChange);
  };
}
