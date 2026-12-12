import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { vi } from "vitest";
import { routes } from "@/routes";

/** JSON bodies are decoded; anything else (e.g. multipart uploads) is kept as raw text. */
function parseBody(text: string): unknown {
  if (!text) return undefined;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export interface Mocked {
  status: number;
  body?: unknown;
}

/**
 * Stub `fetch` with a table of `"METHOD /path"` -> response (or a function of the request).
 * Unlisted requests fail the test loudly instead of silently hitting the network.
 */
export function mockApi(
  table: Record<string, Mocked | ((req: Request) => Mocked)>,
) {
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
