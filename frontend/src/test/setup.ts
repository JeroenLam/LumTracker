import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";
import { GROUP_STORAGE_KEY } from "@/features/library/useGroupMode";

// Own groups are the default library view; most tests exercise the plain list, so they opt out.
// Tests of the default itself call `localStorage.removeItem(GROUP_STORAGE_KEY)`.
beforeEach(() => localStorage.setItem(GROUP_STORAGE_KEY, "none"));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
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
