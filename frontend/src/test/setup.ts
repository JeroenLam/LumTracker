import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";
import { clearPrefs, writePrefs } from "@/features/library/prefs";

// Own groups are the default library view; most tests exercise the plain list, so they opt out.
// Tests of the default itself call `clearPrefs()`.
beforeEach(() => {
  writePrefs({ group: "none" });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
  clearPrefs();
  document.documentElement.classList.remove("dark");
});

// jsdom has no matchMedia.
if (!window.matchMedia) {
  window.matchMedia = (query: string) =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }) as MediaQueryList;
}
