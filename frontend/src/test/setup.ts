import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";
import { clearPrefs, writePrefs } from "@/features/library/prefs";
import { clearUiModeSetting } from "@/ui/prefs";

// jsdom has no matchMedia: nothing matches (so Auto resolves to the desktop layout).
const defaultMatchMedia = ((query: string) =>
  ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  }) as MediaQueryList) as typeof window.matchMedia;
window.matchMedia = defaultMatchMedia;

// Own groups are the default library view; most tests exercise the plain list, so they opt out.
// Tests of the default itself call `clearPrefs()`.
beforeEach(() => {
  writePrefs({ group: "none" });
  writePrefs({ group: "none" }, "read");
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
  clearPrefs();
  clearUiModeSetting();
  window.matchMedia = defaultMatchMedia;
  delete document.documentElement.dataset.uiMode;
  document.documentElement.classList.remove("dark");
});

