/**
 * UI scale: a per-browser zoom of the whole interface, for screens where everything renders too
 * small (a phone that lays pages out wide, a small Android display size) or too large. It scales
 * the root font size, which every `rem`-based size follows (text, spacing, controls, icons).
 *
 * Stored in localStorage (`lumtracker_scale`, a percentage); `index.html` applies it before the
 * first paint so there is no flash at 100%.
 */
export const SCALE_KEY = "lumtracker_scale";
const EVENT = "lumtracker:scale";

/** The choices offered under Settings > General > Display (percent). */
export const SCALES = [80, 90, 100, 110, 125, 150, 175, 200, 250, 300] as const;
export type UiScale = (typeof SCALES)[number];
export const DEFAULT_SCALE: UiScale = 100;

function parse(raw: string | null): UiScale {
  const n = Number(raw);
  return (SCALES as readonly number[]).includes(n) ? (n as UiScale) : DEFAULT_SCALE;
}

export function readScale(): UiScale {
  try {
    return parse(window.localStorage.getItem(SCALE_KEY));
  } catch {
    return DEFAULT_SCALE; // storage blocked: stay at 100%
  }
}

/** Set the root font size for ``scale`` (100% clears the override). */
export function applyScale(scale: UiScale): void {
  document.documentElement.style.fontSize = scale === DEFAULT_SCALE ? "" : `${scale}%`;
}

export function writeScale(scale: UiScale): void {
  try {
    if (scale === DEFAULT_SCALE) window.localStorage.removeItem(SCALE_KEY);
    else window.localStorage.setItem(SCALE_KEY, String(scale));
  } catch {
    // nothing to persist to; the scale still applies until the page is reloaded
  }
  applyScale(scale);
  window.dispatchEvent(new Event(EVENT));
}

/** Subscribe to changes made in this tab or in another tab. */
export function subscribeScale(onChange: () => void): () => void {
  const onStorage = (e: StorageEvent) => {
    if (e.key === SCALE_KEY || e.key === null) {
      applyScale(readScale());
      onChange();
    }
  };
  window.addEventListener(EVENT, onChange);
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener(EVENT, onChange);
    window.removeEventListener("storage", onStorage);
  };
}
