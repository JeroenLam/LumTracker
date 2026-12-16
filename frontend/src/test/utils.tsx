import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { vi } from "vitest";
import { routes } from "@/routes";
import { NARROW_QUERY, TOUCH_QUERY } from "@/ui/detect";

/** JSON bodies are decoded; anything else (e.g. multipart uploads) is kept as raw text. */
function parseBody(text: string): unknown {
  if (!text) return undefined;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/** What `GET /api/modules` answers when nothing is hidden. */
export const ALL_MODULES = [
  { id: "watch", label: "Watch", media_types: ["anime", "movie", "series"], enabled: true },
  { id: "read", label: "Read", media_types: ["manga", "book"], enabled: true },
  { id: "games", label: "Games", media_types: [], enabled: true },
];

export interface Mocked {
  status: number;
  body?: unknown;
}

/**
 * Stub `fetch` with a table of `"METHOD /path"` -> response (or a function of the request).
 * Unlisted requests fail the test loudly instead of silently hitting the network.
 */
export function mockApi(
  given: Record<string, Mocked | ((req: Request) => Mocked)>,
) {
  // Every page shell asks for the modules; unless a test says otherwise all of them are enabled.
  const table: Record<string, Mocked | ((req: Request) => Mocked)> = {
    "GET /api/modules": { status: 200, body: ALL_MODULES },
    // Every Games page asks for the play groups; none unless a test lists some.
    "GET /api/games/groups": { status: 200, body: { items: [] } },
    ...given,
  };
  const calls: { key: string; body: unknown }[] = [];
  const fetchMock = vi.fn(
    async (input: Request | string | URL, init?: RequestInit) => {
      const req =
        input instanceof Request
          ? input
          : new Request(new URL(String(input), "http://localhost"), init);
      const path = new URL(req.url).pathname;
      const key = `${req.method} ${path}`;
      const text = await req.clone().text();
      calls.push({ key, body: parseBody(text) });
      const entry = table[key];
      if (!entry) throw new Error(`Unmocked request: ${key}`);
      const { status, body } = typeof entry === "function" ? entry(req) : entry;
      return new Response(body === undefined ? null : JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    },
  );
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

export const user = {
  id: 1,
  username: "admin",
  is_admin: true,
  is_active: true,
  has_password: true,
};

export function status(over: Record<string, unknown> = {}) {
  return {
    status: 200,
    body: {
      mode: "local",
      setup_required: false,
      authenticated: false,
      user: null,
      ...over,
    },
  };
}

export function renderApp(path = "/") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const utils = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { ...utils, router, client };
}

/**
 * Fake `matchMedia` for the UI-mode detection queries. `set` changes the device and notifies
 * listeners, like a resize or a rotation would. Restored after each test by `test/setup.ts`.
 */
export function mockViewport(
  initial: { narrow?: boolean; touch?: boolean; screen?: number } = {},
) {
  const state = { narrow: initial.narrow ?? false, touch: initial.touch ?? false };
  // The physical screen's shorter side in CSS px; a phone unless a test says otherwise.
  const screenSide = initial.screen ?? 412;
  Object.defineProperty(window, "screen", {
    configurable: true,
    value: { width: screenSide, height: Math.round(screenSide * 2.2) },
  });
  const listeners = new Set<() => void>();
  window.matchMedia = ((query: string) => ({
    get matches() {
      return query === NARROW_QUERY ? state.narrow : query === TOUCH_QUERY ? state.touch : false;
    },
    media: query,
    onchange: null,
    addEventListener: (_type: string, cb: () => void) => listeners.add(cb),
    removeEventListener: (_type: string, cb: () => void) => listeners.delete(cb),
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
  return {
    listeners,
    set(change: { narrow?: boolean; touch?: boolean }) {
      Object.assign(state, change);
      for (const cb of [...listeners]) cb();
    },
  };
}
