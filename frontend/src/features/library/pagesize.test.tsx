import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import {
  mockApi,
  mockViewport,
  renderApp,
  status,
  user,
  type Mocked,
} from "@/test/utils";
import { parseParams, toPageSize, toSearchParams, DEFAULT_SAVED } from "./params";
import { LIBRARY_COOKIE, readPrefs, writePrefs } from "./prefs";
import { flatQuery, franchiseQuery, groupsQuery } from "./queries";
import { neighbours } from "./prefetch";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

function entry(id: number) {
  return {
    id,
    status: "current",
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
      title: `Title ${id}`,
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
    total: 300,
    by_status: { current: 300 },
    by_type: { anime: 300 },
    mean_score: null,
    minutes_watched: 0,
    units_consumed: {},
  },
} as Mocked;

const flat = (total = 300): ((req: Request) => Mocked) => (req) => {
  const q = new URL(req.url).searchParams;
  const offset = Number(q.get("offset"));
  const limit = Number(q.get("limit"));
  const n = Math.max(0, Math.min(limit, total - offset));
  return {
    status: 200,
    body: {
      items: Array.from({ length: n }, (_, i) => entry(offset + i + 1)),
      total,
      limit,
      offset,
    },
  };
};

const franchises = (req: Request): Mocked => {
  const q = new URL(req.url).searchParams;
  return {
    status: 200,
    body: {
      items: [
        { key: "f1", title: "Saga", size: 1, entries: [entry(1)] },
      ],
      total: 1,
      limit: Number(q.get("limit")),
      offset: 0,
    },
  };
};

const groupsPage = (req: Request): Mocked => {
  const q = new URL(req.url).searchParams;
  return {
    status: 200,
    body: {
      items: [{ kind: "entry", entry: entry(1) }],
      total: 1,
      limit: Number(q.get("limit")),
      offset: 0,
    },
  };
};

const setup = () =>
  mockApi({
    ...auth,
    "GET /api/library": flat(),
    "GET /api/library/franchises": franchises,
    "GET /api/groups/library": groupsPage,
    "GET /api/library/stats": stats,
  });

/** Query strings of the requests for one listing endpoint. */
const reqs = (
  api: { fetchMock: { mock: { calls: unknown[][] } } },
  path: string,
) =>
  api.fetchMock.mock.calls
    .map((c) => new URL((c[0] as Request).url))
    .filter((u) => u.pathname === path)
    .map((u) => u.searchParams);

describe("page size setting (cookie and URL)", () => {
  it("round trips through the library cookie and ignores corrupt or unknown values", () => {
    expect(readPrefs().pageSize).toBe(24);
    writePrefs({ pageSize: 100 });
    expect(readPrefs().pageSize).toBe(100);
    // Other settings are kept.
    writePrefs({ view: "list" });
    expect(readPrefs()).toMatchObject({ view: "list", pageSize: 100 });
    for (const bad of [77, "100", null, 0, 1000, -24]) {
      document.cookie = `${LIBRARY_COOKIE}=${encodeURIComponent(
        JSON.stringify({ pageSize: bad }),
      )}; Path=/`;
      expect(readPrefs().pageSize).toBe(24);
    }
    document.cookie = `${LIBRARY_COOKIE}=%7Bnot json; Path=/`;
    expect(readPrefs().pageSize).toBe(24);
    expect(toPageSize(48)).toBe(48);
    expect(toPageSize(49)).toBe(24);
  });

  it("lets ?limit override the saved size for one view, and leaves a saved size out of the URL", () => {
    const saved = { ...DEFAULT_SAVED, pageSize: 100 as const };
    expect(parseParams(new URLSearchParams(""), saved).pageSize).toBe(100);
    expect(parseParams(new URLSearchParams("limit=48"), saved).pageSize).toBe(48);
    expect(parseParams(new URLSearchParams("limit=13"), saved).pageSize).toBe(100);
    expect(parseParams(new URLSearchParams("limit=abc")).pageSize).toBe(24);
    const p = parseParams(new URLSearchParams("limit=48&page=2"), saved);
    expect(toSearchParams(p, saved).toString()).toBe("limit=48&page=2");
    expect(toSearchParams({ ...p, pageSize: 100 }, saved).has("limit")).toBe(false);
  });

  it("puts the size into every query key and request, so prefetched pages match", () => {
    const a = parseParams(new URLSearchParams("limit=48&page=3"));
    const b = parseParams(new URLSearchParams("limit=100&page=3"));
    for (const q of [flatQuery, franchiseQuery, groupsQuery]) {
      expect(JSON.stringify(q(a).queryKey)).not.toBe(JSON.stringify(q(b).queryKey));
      expect(JSON.stringify(q(a).queryKey)).toContain('"limit":48');
      expect(JSON.stringify(q(a).queryKey)).toContain('"offset":96');
    }
    // The next page the prefetcher plans uses the same size.
    const next = neighbours(a, {}, true).find((n) => n.page === 4);
    expect(next?.pageSize).toBe(48);
    expect(flatQuery(next!).queryKey).toEqual(flatQuery({ ...a, page: 4 }).queryKey);
  });
});

describe("per page control", () => {
  it("sends limit and offset in all three modes, saves the choice and survives a reload", async () => {
    const api = setup();
    const { router, unmount } = renderApp("/watch/library?group=none");
    await screen.findByRole("list", { name: "Library entries" });
    expect(reqs(api, "/api/library").at(-1)!.get("limit")).toBe("24");
    expect(screen.getByText(/Page 1 of 13 · 1–24 of 300 entries/)).toBeInTheDocument();

    const select = screen.getByRole("combobox", { name: "Per page" });
    expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "24 per page",
      "48 per page",
      "100 per page",
      "200 per page",
    ]);
    await userEvent.selectOptions(select, "100");
    await waitFor(() =>
      expect(reqs(api, "/api/library").at(-1)!.get("limit")).toBe("100"),
    );
    expect(
      reqs(api, "/api/library").some(
        (q) => q.get("limit") === "100" && q.get("offset") === "0",
      ),
    ).toBe(true);
    expect(readPrefs().pageSize).toBe(100);
    expect(new URLSearchParams(router.state.location.search).has("limit")).toBe(false);
    expect(await screen.findByText(/Page 1 of 3 · 1–100 of 300 entries/)).toBeInTheDocument();
    expect(
      within(screen.getByRole("list", { name: "Library entries" })).getAllByRole("listitem"),
    ).toHaveLength(100);

    // Page 3 is the short last page.
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await userEvent.click(await screen.findByRole("button", { name: "Next" }));
    expect(await screen.findByText(/Page 3 of 3 · 201–300 of 300 entries/)).toBeInTheDocument();
    expect(reqs(api, "/api/library").some((q) => q.get("offset") === "200")).toBe(true);

    // Changing the size goes back to page 1.
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Per page" }), "200");
    expect(await screen.findByText(/Page 1 of 2 · 1–200 of 300 entries/)).toBeInTheDocument();
    expect(router.state.location.search).toBe("");
    unmount();

    // A later visit starts with the saved size, in every grouping mode.
    renderApp("/watch/library?group=franchise");
    await screen.findByRole("region", { name: "Franchise Saga" });
    expect(reqs(api, "/api/library/franchises").at(-1)!.get("limit")).toBe("200");
    expect(screen.getByRole("combobox", { name: "Per page" })).toHaveValue("200");
  });

  it("applies to my groups", async () => {
    writePrefs({ pageSize: 48, group: "custom" });
    const api = setup();
    renderApp("/watch/library?group=custom");
    await waitFor(() =>
      expect(reqs(api, "/api/groups/library").at(-1)!.get("limit")).toBe("48"),
    );
    expect(reqs(api, "/api/groups/library")[0]!.get("offset")).toBe("0");
  });

  it("lets ?limit win for one view without saving it", async () => {
    writePrefs({ pageSize: 100 });
    const api = setup();
    renderApp("/watch/library?group=none&limit=48");
    await screen.findByRole("list", { name: "Library entries" });
    expect(reqs(api, "/api/library").at(-1)!.get("limit")).toBe("48");
    expect(screen.getByRole("combobox", { name: "Per page" })).toHaveValue("48");
    expect(readPrefs().pageSize).toBe(100);
  });

  it("never shows an empty page when the page is past the end", async () => {
    const api = setup();
    const { router } = renderApp("/watch/library?group=none&page=9&limit=100");
    expect(await screen.findByText(/Page 3 of 3 · 201–300 of 300 entries/)).toBeInTheDocument();
    expect(router.state.location.search).toBe("?limit=100&page=3");
    expect(reqs(api, "/api/library").some((q) => q.get("offset") === "200")).toBe(true);
  });

  it("is in the mobile Filter and sort sheet", async () => {
    mockViewport({ narrow: true });
    const api = setup();
    renderApp("/watch/library?group=none");
    await screen.findByRole("list", { name: "Library entries" });
    expect(screen.queryByRole("combobox", { name: "Per page" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Filter and sort/ }));
    const sheet = screen.getByRole("dialog", { name: "Filter and sort" });
    await userEvent.selectOptions(
      within(sheet).getByRole("combobox", { name: "Per page" }),
      "48",
    );
    await waitFor(() =>
      expect(reqs(api, "/api/library").at(-1)!.get("limit")).toBe("48"),
    );
    expect(readPrefs().pageSize).toBe(48);
  });
});
