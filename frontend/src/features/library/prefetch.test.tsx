import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { canPrefetch } from "@/api/prefetch";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";
import { parseParams } from "./params";
import { neighbours } from "./prefetch";
import { flatQuery } from "./queries";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

function entry(id: number, st = "current", title = `Title ${id}`) {
  return {
    id,
    status: st,
    progress: 3,
    progress_volumes: null,
    score: null,
    notes: null,
    repeat_count: 0,
    started_on: null,
    completed_on: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    media: {
      id: 100 + id,
      title,
      media_type: "anime",
      cover_url: null,
      genres: [],
      format: null,
      release_status: "releasing",
      unit_count: 12,
      volume_count: null,
    },
  };
}

const stats = {
  status: 200,
  body: {
    total: 7,
    by_status: { planning: 1, current: 4, completed: 2, paused: 0, dropped: 0, repeating: 0 },
    by_type: { anime: 5, manga: 2 },
    mean_score: null,
    minutes_watched: 0,
    units_consumed: {},
  },
};

/** One entry per status, titled after the tab, so a test can tell which listing it is looking at. */
function listing(req: Request): Mocked {
  const q = new URL(req.url).searchParams;
  const s = q.get("status") ?? "";
  const t = q.get("media_type");
  const title = `${s || "all"}${t ? `-${t}` : ""} item`;
  return {
    status: 200,
    body: { items: [entry(1, s || "current", title)], total: 1, limit: 24, offset: 0 },
  };
}

const lists = (fetchMock: { mock: { calls: unknown[][] } }) =>
  fetchMock.mock.calls
    .map((c) => new URL((c[0] as Request).url))
    .filter((u) => u.pathname === "/api/library")
    .map((u) => u.searchParams);

/** Requests for a status tab (not for a media-type chip combined with it). */
const of = (sp: URLSearchParams[], key: string, value: string) =>
  sp.filter((q) => q.get(key) === value && (key === "media_type" || !q.get("media_type")));

const setup = (extra: Parameters<typeof mockApi>[0] = {}) =>
  mockApi({
    ...auth,
    "GET /api/library": listing,
    "GET /api/library/stats": stats,
    ...extra,
  });

afterEach(() => {
  Reflect.deleteProperty(navigator, "connection");
});

describe("library prefetching", () => {
  it("warms the other tabs and chips once each, with the current filters", async () => {
    const api = setup();
    renderApp("/watch/library?sort=title");
    await screen.findByRole("link", { name: "all item" });
    // Tabs with a zero count (paused, dropped, repeating) are not worth a request.
    await waitFor(() => expect(lists(api.fetchMock)).toHaveLength(1 + 3 + 1));
    const sp = lists(api.fetchMock);
    for (const s of ["planning", "current", "completed"])
      expect(of(sp, "status", s)).toHaveLength(1);
    // Only the module's own chips: anime (movies and series are empty, manga belongs to Read).
    expect(of(sp, "media_type", "anime")).toHaveLength(1);
    expect(of(sp, "media_type", "manga")).toHaveLength(0);
    expect(sp.every((q) => q.get("module") === "watch")).toBe(true);
    expect(sp.every((q) => q.get("sort") === "title" && q.get("offset") === "0")).toBe(true);
    expect(of(sp, "status", "paused")).toHaveLength(0);
    // Nothing is requested twice, however long we wait.
    await new Promise((r) => setTimeout(r, 200));
    expect(lists(api.fetchMock)).toHaveLength(5);
  });

  it("uses the very keys the hooks read (hook and prefetch cannot drift)", async () => {
    setup();
    const { client } = renderApp("/watch/library?status=current");
    await screen.findByRole("link", { name: "current item" });
    const p = parseParams(new URLSearchParams("status=current"), { mode: "none", sort: "updated", dir: "", hideCompleted: false, pageSize: 24 });
    expect(client.getQueryData(flatQuery(p).queryKey)).toBeDefined();
    await waitFor(() =>
      expect(client.getQueryData(flatQuery({ ...p, status: "planning" }).queryKey)).toBeDefined(),
    );
  });

  it("prefetches a tab on hover, once", async () => {
    const api = setup();
    renderApp("/watch/library");
    await screen.findByRole("link", { name: "all item" });
    const paused = screen.getByRole("tab", { name: /Paused/ });
    await userEvent.hover(paused);
    await waitFor(() => expect(of(lists(api.fetchMock), "status", "paused")).toHaveLength(1));
    await userEvent.unhover(paused);
    await userEvent.hover(paused);
    await userEvent.click(paused);
    await new Promise((r) => setTimeout(r, 150));
    expect(of(lists(api.fetchMock), "status", "paused")).toHaveLength(1);
  });

  it("shows a prefetched tab at once, without loading state or new request", async () => {
    const api = setup();
    renderApp("/watch/library");
    await screen.findByRole("link", { name: "all item" });
    await waitFor(() => expect(of(lists(api.fetchMock), "status", "completed")).toHaveLength(1));
    await new Promise((r) => setTimeout(r, 100));
    const before = lists(api.fetchMock).length;
    act(() => screen.getByRole("tab", { name: /Completed/ }).click());
    // Same tick: the tab is selected, the cached list is there, nothing is busy.
    expect(screen.getByRole("tab", { name: /Completed/ })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("link", { name: "completed item" })).toBeInTheDocument();
    expect(screen.queryByText("Loading library")).not.toBeInTheDocument();
    expect(screen.queryByTestId("library-progress")).not.toBeInTheDocument();
    expect(document.querySelector('[aria-busy="true"]')).toBeNull();
    await new Promise((r) => setTimeout(r, 150));
    expect(of(lists(api.fetchMock), "status", "completed")).toHaveLength(1);
    expect(lists(api.fetchMock).length).toBeGreaterThanOrEqual(before);
  });

  it("dims the previous list and shows progress on a cold switch", async () => {
    // Data Saver keeps the cache cold so the click is a real round trip.
    Object.defineProperty(navigator, "connection", { configurable: true, value: { saveData: true } });
    let release: () => void = () => {};
    const gate = new Promise<void>((r) => (release = r));
    setup();
    const real = globalThis.fetch;
    vi.stubGlobal("fetch", async (input: Request) => {
      if (new URL(input.url).searchParams.get("status") === "current") await gate;
      return real(input);
    });
    renderApp("/watch/library");
    await screen.findByRole("link", { name: "all item" });
    const current = screen.getByRole("tab", { name: /Current/ });
    await userEvent.click(current);
    expect(current).toHaveAttribute("aria-selected", "true"); // optimistic
    // Never blank: the old list stays, marked busy.
    expect(screen.getByRole("link", { name: "all item" })).toBeInTheDocument();
    const panel = screen.getByRole("link", { name: "all item" }).closest("[aria-busy]")!;
    await waitFor(() => expect(panel).toHaveAttribute("aria-busy", "true"));
    expect(await screen.findByTestId("library-progress")).toBeInTheDocument();
    expect(panel).toHaveClass("opacity-60");
    expect(document.querySelector("[aria-live=polite]")).toHaveTextContent("Loading library");
    release();
    expect(await screen.findByRole("link", { name: "current item" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByTestId("library-progress")).not.toBeInTheDocument());
    expect(panel).toHaveAttribute("aria-busy", "false");
  });

  it("does not prefetch with Data Saver on", async () => {
    Object.defineProperty(navigator, "connection", { configurable: true, value: { saveData: true } });
    const api = setup();
    renderApp("/watch/library");
    await screen.findByRole("link", { name: "all item" });
    await userEvent.hover(screen.getByRole("tab", { name: /Planning/ }));
    await new Promise((r) => setTimeout(r, 250));
    expect(lists(api.fetchMock)).toHaveLength(1);
  });

  it("refetches a prefetched tab after a mutation", async () => {
    const api = setup({
      "PATCH /api/library/1": { status: 200, body: entry(1) },
    });
    renderApp("/watch/library");
    await screen.findByRole("link", { name: "all item" });
    await waitFor(() => expect(of(lists(api.fetchMock), "status", "planning")).toHaveLength(1));
    await userEvent.click(screen.getByRole("button", { name: "Add one episode to all item" }));
    await waitFor(() => expect(api.calls.some((c) => c.key === "PATCH /api/library/1")).toBe(true));
    await userEvent.click(screen.getByRole("tab", { name: /Planning/ }));
    // Cached copy first, then the invalidation makes the page ask again.
    expect(await screen.findByRole("link", { name: "planning item" })).toBeInTheDocument();
    await waitFor(() => expect(of(lists(api.fetchMock), "status", "planning")).toHaveLength(2));
  });

  it("warms the media page after the pointer rests on a card, not while scrolling past", async () => {
    const api = setup({
      "GET /api/media/101": { status: 200, body: { id: 101, title: "x" } },
    });
    renderApp("/watch/library");
    const link = await screen.findByRole("link", { name: "all item" });
    await userEvent.hover(link);
    await userEvent.unhover(link);
    await new Promise((r) => setTimeout(r, 250));
    expect(api.calls.some((c) => c.key === "GET /api/media/101")).toBe(false);
    await userEvent.hover(link);
    await waitFor(() => expect(api.calls.filter((c) => c.key === "GET /api/media/101")).toHaveLength(1));
    await userEvent.unhover(link);
    await userEvent.hover(link);
    await new Promise((r) => setTimeout(r, 250));
    expect(api.calls.filter((c) => c.key === "GET /api/media/101")).toHaveLength(1);
  });
});

describe("prefetch plan", () => {
  const p = parseParams(new URLSearchParams("status=current&page=1"));
  it("leaves out the current tab, empty tabs and, without more pages, the next page", () => {
    const out = neighbours(p, { total: 7, byStatus: { planning: 1, current: 4 }, byType: { anime: 3 } }, false);
    expect(out.filter((o) => !o.type).map((o) => o.status || "all")).toEqual(["all", "planning"]);
    expect(out.filter((o) => o.type).map((o) => o.type)).toEqual(["anime"]);
    expect(out.some((o) => o.page > 1)).toBe(false);
  });
  it("adds the next page when there are more", () => {
    expect(neighbours(p, {}, true).some((o) => o.page === 2)).toBe(true);
  });
  it("plans nothing for an empty library", () => {
    expect(neighbours(p, { total: 0 }, false)).toEqual([]);
  });
});

describe("canPrefetch", () => {
  it("is false offline, on Data Saver, on 2G and in a hidden tab", () => {
    expect(canPrefetch()).toBe(true);
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    expect(canPrefetch()).toBe(false);
    vi.restoreAllMocks();
    Object.defineProperty(navigator, "connection", { configurable: true, value: { saveData: true } });
    expect(canPrefetch()).toBe(false);
    Object.defineProperty(navigator, "connection", { configurable: true, value: { effectiveType: "2g" } });
    expect(canPrefetch()).toBe(false);
    Reflect.deleteProperty(navigator, "connection");
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    expect(canPrefetch()).toBe(false);
  });
});
