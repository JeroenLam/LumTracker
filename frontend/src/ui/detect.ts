import type { UiMode } from "./prefs";

/** Narrower than Tailwind's `md` breakpoint. */
export const NARROW_QUERY = "(max-width: 767.98px)";
/** A touch-first device: the primary pointer is coarse and nothing can hover. */
export const TOUCH_QUERY = "(pointer: coarse) and (hover: none)";

const QUERIES = [NARROW_QUERY, TOUCH_QUERY] as const;

/** Phones are smaller than this (CSS px) on their shorter side; tablets and foldables are not. */
export const PHONE_SCREEN_MAX = 768;

/** A touch-first device (coarse pointer, nothing can hover), whatever its screen or layout size. */
export function isTouchFirst(): boolean {
  if (typeof window === "undefined" || !window.matchMedia) return false;
  return window.matchMedia(TOUCH_QUERY).matches;
}

/** What the browser reports, for the readout under Settings > Display (helps when Auto guesses wrong). */
export function describeEnvironment(): string {
  if (typeof window === "undefined") return "";
  const px = (w: number, h: number) => `${Math.round(w)}x${Math.round(h)}`;
  const parts = [
    `page layout ${px(window.innerWidth, window.innerHeight)} px`,
    `screen ${px(window.screen?.width || 0, window.screen?.height || 0)} px`,
    `pixel ratio ${Math.round((window.devicePixelRatio || 1) * 100) / 100}`,
    `touch-first ${isTouchFirst() ? "yes" : "no"}`,
  ];
  return parts.join(", ");
}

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
