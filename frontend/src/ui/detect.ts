import type { UiMode } from "./prefs";

/** Narrower than Tailwind's `md` breakpoint. */
export const NARROW_QUERY = "(max-width: 767.98px)";
/** A touch-first device: the primary pointer is coarse and nothing can hover. */
export const TOUCH_QUERY = "(pointer: coarse) and (hover: none)";

const QUERIES = [NARROW_QUERY, TOUCH_QUERY] as const;

/** Phones are smaller than this (CSS px) on their shorter side; tablets and foldables are not. */
export const PHONE_SCREEN_MAX = 768;

/**
 * A touch-first device whose *screen* is phone-sized. Unlike the viewport width this does not
 * change with the browser's "Desktop site" mode (which lays pages out at ~980px) or with
 * pinch-zoom, so a phone stays a phone.
 */
export function isTouchPhone(): boolean {
  if (typeof window === "undefined" || !window.matchMedia) return false;
  if (!window.matchMedia(TOUCH_QUERY).matches) return false;
  const shorter = Math.min(window.screen?.width || 0, window.screen?.height || 0);
  return shorter < PHONE_SCREEN_MAX;
}

/**
 * What Auto picks: mobile when the viewport is narrow, or on a touch-first phone at any layout
 * width (e.g. in "Desktop site" mode). Tablets and foldables with a wide viewport get the
 * desktop layout, which uses their space better.
 */
export function detectMode(): UiMode {
  if (typeof window === "undefined" || !window.matchMedia) return "desktop";
  if (window.matchMedia(NARROW_QUERY).matches) return "mobile";
  return isTouchPhone() ? "mobile" : "desktop";
}

/** Subscribe to changes of either query (resize, rotation, a keyboard being attached). */
export function subscribeDetection(onChange: () => void): () => void {
  const lists = QUERIES.map((q) => window.matchMedia(q));
  for (const l of lists) l.addEventListener("change", onChange);
  return () => {
    for (const l of lists) l.removeEventListener("change", onChange);
  };
}
