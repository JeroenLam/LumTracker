import { vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";
import { readPrefs, writePrefs } from "./prefs";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

function entry(
  id: number,
  over: Record<string, unknown> = {},
  media: Record<string, unknown> = {},
) {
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
      genres: ["Action"],
      format: null,
      release_status: "releasing",
      unit_count: 12,
      volume_count: null,
      ...media,
    },
    ...over,
  };
}

const stats = {
  status: 200,
  body: {
    total: 7,
    by_status: {
      planning: 1,
      current: 4,
      completed: 2,
      paused: 0,
      dropped: 0,
      repeating: 0,
    },
    by_type: { anime: 5, manga: 2 },
    mean_score: null,
    minutes_watched: 0,
    units_consumed: {},
  },
};

/** `/api/library/stats` as the server answers it: only the requested module's types. */
const statsOf = (req: Request): Mocked => {
  const types = new URL(req.url).searchParams.get("module") === "read" ? ["manga"] : ["anime", "movie", "series"];
  const by_type = Object.fromEntries(Object.entries(stats.body.by_type).filter(([t]) => types.includes(t)));
  return { status: 200, body: { ...stats.body, by_type } };
};

const page = (items: unknown[], total = items.length, offset = 0): Mocked => ({
  status: 200,
  body: { items, total, limit: 24, offset },
});

/** Query string of the most recent GET /api/library (not stats). */
const queryOf = (
  _calls: unknown,
  fetchMock: { mock: { calls: unknown[][] } },
) => {
  const lists = fetchMock.mock.calls
    .map((c) => new URL((c[0] as Request).url))
    .filter((u) => u.pathname === "/api/library");
  return lists.at(-1)!.searchParams;
};

describe("library page", () => {
  it("narrows the status tab counts to the selected media type", async () => {
    const byType = (type: string | null) =>
      type === "movie"
        ? {
            total: 2,
            by_status: {
              planning: 0,
              current: 1,
              completed: 1,
              paused: 0,
              dropped: 0,
              repeating: 0,
            },
          }
        : { total: 7, by_status: stats.body.by_status };
    const { fetchMock } = mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": (req) => ({
        status: 200,
        body: {
          ...stats.body,
          ...byType(new URL(req.url).searchParams.get("type")),
        },
      }),
    });
    renderApp("/watch/library");
    const tabs = await screen.findByRole("tablist", { name: "Status" });
    await waitFor(() =>
      expect(
        within(tabs).getByRole("tab", { name: /Current/ }),
      ).toHaveTextContent("4"),
    );
    await userEvent.click(
      within(screen.getByRole("group", { name: "Media type" })).getByRole(
        "button",
        {
          name: /Movies/,
        },
      ),
    );
    await waitFor(() =>
      expect(
        within(tabs).getByRole("tab", { name: /Current/ }),
      ).toHaveTextContent("1"),
    );
    expect(within(tabs).getByRole("tab", { name: /All/ })).toHaveTextContent(
      "2",
    );
    expect(
      within(tabs).getByRole("tab", { name: /Completed/ }),
    ).toHaveTextContent("1");
    // The type chips keep counting the whole library.
    expect(
      within(screen.getByRole("group", { name: "Media type" })).getByRole(
        "button",
        {
          name: /Anime/,
        },
      ),
    ).toHaveTextContent("5");
    const statsCalls = fetchMock.mock.calls
      .map((c) => new URL((c[0] as Request).url))
      .filter((u) => u.pathname === "/api/library/stats");
    expect(statsCalls.at(-1)!.searchParams.get("type")).toBe("movie");
  });

  it("narrows the type chip counts to the selected status", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": (req) => {
        const status = new URL(req.url).searchParams.get("status");
        return {
          status: 200,
          body: {
            ...stats.body,
            by_type:
              status === "paused"
                ? { anime: 6, manga: 3, movie: 2 }
                : stats.body.by_type,
          },
        };
      },
    });
    renderApp("/watch/library?status=paused");
    const chips = await screen.findByRole("group", { name: "Media type" });
    await waitFor(() =>
      expect(
        within(chips).getByRole("button", { name: /Anime/ }),
      ).toHaveTextContent("6"),
    );
    // "All" is the sum of the per-type counts, so the chips add up to the status tab.
    expect(
      within(chips).getByRole("button", { name: /^All/ }),
    ).toHaveTextContent("11");
    expect(
      within(chips).getByRole("button", { name: /Movies/ }),
    ).toHaveTextContent("2");
  });

  it("tints each card by the entry status", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([
        entry(1, { status: "completed" }),
        entry(2, { status: "dropped" }),
        entry(3, { status: "current" }),
      ]),
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library");
    const card = async (n: number) =>
      (await screen.findByRole("link", { name: `Title ${n}` })).closest("li");
    expect(await card(1)).toHaveClass("bg-emerald-500/10");
    expect(await card(2)).toHaveClass("bg-rose-500/10");
    expect(await card(3)).toHaveClass("bg-white");
  });

  it("renders entries with progress, score and links, tabs with counts", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([
        entry(1, { score: 85 }),
        entry(
          2,
          { progress: 5 },
          { media_type: "manga", unit_count: null, title: "Berserk" },
        ),
      ]),
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library");
    expect(
      await screen.findByRole("link", { name: "Title 1" }),
    ).toHaveAttribute("href", "/watch/media/101");
    expect(screen.getByText("3 / 12 episodes")).toBeInTheDocument();
    expect(screen.getByText("5 chapters")).toBeInTheDocument();
    expect(screen.getByText("★ 8.5")).toBeInTheDocument();
    const tabs = screen.getByRole("tablist", { name: "Status" });
    await waitFor(() =>
      expect(
        within(tabs).getByRole("tab", { name: /Current\s*4/ }),
      ).toBeInTheDocument(),
    );
    expect(within(tabs).getByRole("tab", { name: /All\s*7/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(within(tabs).getAllByRole("tab")).toHaveLength(7);
  });

  it("reads filters from the URL and writes tab, type, sort and direction back", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": stats,
    });
    const { router } = renderApp(
      "/read/library?status=paused&genre=Drama&sort=title",
    );
    await screen.findByRole("link", { name: "Title 1" });
    let q = queryOf(api.calls, api.fetchMock);
    expect(q.get("status")).toBe("paused");
    expect(q.get("genre")).toBe("Drama");
    expect(q.get("sort")).toBe("title");
    expect(q.get("offset")).toBe("0");

    await userEvent.click(screen.getByRole("tab", { name: /Completed/ }));
    await waitFor(() =>
      expect(router.state.location.search).toContain("status=completed"),
    );
    await userEvent.click(
      within(screen.getByRole("group", { name: "Media type" })).getByRole(
        "button",
        { name: /Manga/ },
      ),
    );
    await userEvent.selectOptions(screen.getByLabelText("Sort by"), "score");
    await userEvent.click(
      screen.getByRole("button", { name: /switch to ascending/ }),
    );
    await waitFor(() => {
      const s = new URLSearchParams(router.state.location.search);
      expect(s.get("status")).toBe("completed");
      expect(s.get("type")).toBe("manga");
      // Sort and direction are remembered in the library cookie, so they stay out of the URL.
      expect(s.has("sort")).toBe(false);
      expect(s.has("dir")).toBe(false);
    });
    expect(readPrefs("read")).toMatchObject({ sort: "score", dir: "asc" });
    await waitFor(() => {
      q = queryOf(api.calls, api.fetchMock);
      expect(q.get("sort")).toBe("score");
      expect(q.get("media_type")).toBe("manga");
      expect(q.get("descending")).toBe("false");
    });
  });

  it("offers a quick filter chip per media type of the module, with counts", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": statsOf,
    });
    renderApp("/watch/library?type=anime");
    await screen.findByRole("link", { name: "Title 1" });
    const group = screen.getByRole("group", { name: "Media type" });
    await waitFor(() =>
      expect(
        within(group).getByRole("button", { name: /Anime\s*5/ }),
      ).toBeInTheDocument(),
    );
    const chips = within(group).getAllByRole("button");
    // Manga belongs to Read: Watch offers no chip for it, and the total only counts Watch's types.
    expect(chips.map((c) => c.textContent)).toEqual(["All5", "Anime5", "Movies0", "Series0"]);
    expect(within(group).getByRole("button", { name: /Anime/ })).toHaveAttribute("aria-pressed", "true");
    expect(within(group).getByRole("button", { name: /^All/ })).toHaveAttribute("aria-pressed", "false");
  });

  it("offers the Read types (manga and books) in Read", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([entry(1, {}, { media_type: "manga" })]),
      "GET /api/library/stats": statsOf,
    });
    renderApp("/read/library?type=manga");
    await screen.findByRole("link", { name: "Title 1" });
    const group = screen.getByRole("group", { name: "Media type" });
    await waitFor(() => expect(within(group).getByRole("button", { name: /Manga\s*2/ })).toBeInTheDocument());
    expect(within(group).getAllByRole("button").map((c) => c.textContent)).toEqual(["All2", "Manga2", "Books0"]);
  });

  it("ignores a type of another module in the URL", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library?type=manga");
    await screen.findByRole("link", { name: "Title 1" });
    expect(queryOf(api.calls, api.fetchMock).has("media_type")).toBe(false);
  });

  it("shows an accessible progress bar on every entry", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([
        entry(1, { progress: 3 }),
        entry(
          2,
          { progress: 5 },
          { media_type: "manga", unit_count: null, title: "Berserk" },
        ),
        entry(3, { progress: 0, status: "completed" }, { title: "Done" }),
      ]),
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library");
    await screen.findByRole("link", { name: "Title 1" });
    const known = screen.getByRole("progressbar", {
      name: "Progress for Title 1",
    });
    expect(known).toHaveAttribute("aria-valuenow", "3");
    expect(known).toHaveAttribute("aria-valuemax", "12");
    const unknown = screen.getByRole("progressbar", {
      name: "Progress for Berserk",
    });
    expect(unknown).not.toHaveAttribute("aria-valuenow");
    const done = screen.getByRole("progressbar", { name: "Progress for Done" });
    expect(done).toHaveAttribute("aria-valuenow", "12");
    expect(done).toHaveAttribute("aria-valuemax", "12");
  });

  it("debounces the text filter into the URL and the request", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": stats,
    });
    const { router } = renderApp("/watch/library");
    await screen.findByRole("link", { name: "Title 1" });
    await userEvent.type(screen.getByLabelText("Search library"), "nar");
    expect(router.state.location.search).toBe("");
    await waitFor(() => expect(router.state.location.search).toBe("?q=nar"));
    await waitFor(() =>
      expect(queryOf(api.calls, api.fetchMock).get("q")).toBe("nar"),
    );
  });

  it("shows behind and next-release badges in grid and list, and none for planned or dropped", async () => {
    const soon = {
      released_at: new Date(Date.now() + 3 * 3_600_000 + 60_000).toISOString(),
      unit_number: 5,
      season_number: 2,
    };
    mockApi({
      ...auth,
      "GET /api/library": page([
        entry(
          1,
          { behind: 3 },
          { airing: true, next_release: soon, media_type: "series" },
        ),
        entry(2, { behind: 0 }, { airing: true }),
        entry(
          3,
          { behind: 4, status: "dropped" },
          { airing: true, next_release: soon },
        ),
        entry(4, { behind: 4, status: "planning" }),
      ]),
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library");
    await screen.findByRole("link", { name: "Title 1" });
    const badges = () =>
      screen.getAllByTestId("behind-badge").map((b) => b.textContent);
    expect(badges()).toEqual(["3 behind"]);
    expect(screen.getByTestId("next-release-badge")).toHaveTextContent(
      "Next: S02E05 in 3h",
    );
    expect(screen.getAllByTestId("caught-up-badge")).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "list" }));
    expect(badges()).toEqual(["3 behind"]);
    expect(screen.getAllByTestId("next-release-badge")).toHaveLength(1);
  });

  it("restores the saved sort order and direction, and the URL overrides them", async () => {
    writePrefs({ sort: "score", dir: "asc" });
    const api = mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": stats,
    });
    const { unmount } = renderApp("/watch/library");
    await screen.findByRole("link", { name: "Title 1" });
    expect(screen.getByLabelText("Sort by")).toHaveValue("score");
    let q = queryOf(api.calls, api.fetchMock);
    expect(q.get("sort")).toBe("score");
    expect(q.get("descending")).toBe("false");
    unmount();
    renderApp("/watch/library?sort=title");
    await screen.findByRole("link", { name: "Title 1" });
    expect(screen.getByLabelText("Sort by")).toHaveValue("title");
    q = queryOf(api.calls, api.fetchMock);
    expect(q.get("sort")).toBe("title");
    // The URL choice is for this view only; the saved settings are untouched.
    expect(readPrefs()).toMatchObject({ sort: "score", dir: "asc" });
  });

  it("hides completed entries, remembers it in the cookie and lets the URL override", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": stats,
    });
    const { router, unmount } = renderApp("/watch/library?group=none");
    await screen.findByRole("link", { name: "Title 1" });
    const toggle = screen.getByRole("button", { name: "Hide completed" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    expect(queryOf(api.calls, api.fetchMock).has("hide_completed")).toBe(false);
    await userEvent.click(toggle);
    await waitFor(() =>
      expect(queryOf(api.calls, api.fetchMock).get("hide_completed")).toBe(
        "true",
      ),
    );
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    expect(readPrefs().hideCompleted).toBe(true);
    // The saved choice keeps the URL clean.
    expect(new URLSearchParams(router.state.location.search).has("hide")).toBe(
      false,
    );
    unmount();

    // A later visit starts with it on; an explicit URL value wins for that view only.
    const second = renderApp("/watch/library?group=none");
    await screen.findByRole("link", { name: "Title 1" });
    expect(
      screen.getByRole("button", { name: "Hide completed" }),
    ).toHaveAttribute("aria-pressed", "true");
    second.unmount();
    renderApp("/watch/library?group=none&hide=none");
    await screen.findByRole("link", { name: "Title 1" });
    expect(
      screen.getByRole("button", { name: "Hide completed" }),
    ).toHaveAttribute("aria-pressed", "false");
    expect(readPrefs().hideCompleted).toBe(true);
  });

  it("does not send hide_completed while a status tab is selected", async () => {
    writePrefs({ hideCompleted: true });
    const api = mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library?group=none&status=completed");
    await screen.findByRole("link", { name: "Title 1" });
    const q = queryOf(api.calls, api.fetchMock);
    expect(q.get("status")).toBe("completed");
    expect(q.has("hide_completed")).toBe(false);
  });

  it("ignores a corrupt library cookie", async () => {
    document.cookie = "lumtracker_library=%7Bnot-json; Path=/";
    mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library?group=none");
    await screen.findByRole("link", { name: "Title 1" });
    expect(screen.getByRole("button", { name: "grid" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(readPrefs()).toMatchObject({
      view: "grid",
      group: "custom",
      sort: "updated",
      dir: "",
    });
  });

  it("remembers grid/list in the library cookie", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": stats,
    });
    const { unmount } = renderApp("/watch/library");
    await screen.findByRole("link", { name: "Title 1" });
    expect(screen.getByRole("button", { name: "grid" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await userEvent.click(screen.getByRole("button", { name: "list" }));
    expect(readPrefs().view).toBe("list");
    expect(document.cookie).toContain("lumtracker_library=");
    unmount();
    renderApp("/watch/library");
    await screen.findByRole("link", { name: "Title 1" });
    expect(screen.getByRole("button", { name: "list" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("paginates with limit and offset", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/library": (req) => {
        const offset = Number(new URL(req.url).searchParams.get("offset"));
        return page([entry(offset ? 99 : 1)], 30, offset);
      },
      "GET /api/library/stats": stats,
    });
    const { router } = renderApp("/watch/library");
    await screen.findByRole("link", { name: "Title 1" });
    expect(
      screen.getByText(/Page 1 of 2 · 1–24 of 30 entries/),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(
      await screen.findByRole("link", { name: "Title 99" }),
    ).toBeInTheDocument();
    expect(router.state.location.search).toBe("?page=2");
    // (Background prefetches of neighbouring tabs may follow, so look for the page request itself.)
    const second = api.fetchMock.mock.calls
      .map((c) => new URL((c[0] as Request).url))
      .find(
        (u) =>
          u.pathname === "/api/library" &&
          u.searchParams.get("offset") === "24",
      );
    expect(second?.searchParams.get("limit")).toBe("24");
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("shows an empty library with a link to search", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([]),
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library");
    expect(
      await screen.findByText("Your library is empty."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Search for something/ }),
    ).toHaveAttribute("href", "/watch/search");
  });

  it("shows no-results for filters and clears them", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([]),
      "GET /api/library/stats": stats,
    });
    const { router } = renderApp("/watch/library?q=zzz");
    expect(
      await screen.findByText("No entries match these filters."),
    ).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Clear filters" }),
    );
    expect(router.state.location.search).toBe("");
  });

  it("shows an error with retry", async () => {
    let fail = true;
    mockApi({
      ...auth,
      "GET /api/library": () =>
        fail
          ? { status: 500, body: { error: { message: "db down" } } }
          : page([entry(1)]),
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library");
    expect(await screen.findByRole("alert")).toHaveTextContent("db down");
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(
      await screen.findByRole("link", { name: "Title 1" }),
    ).toBeInTheDocument();
  });
});

describe("quick edits", () => {
  it("+1 updates optimistically before the server answers", async () => {
    let progress = 3;
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const api = mockApi({
      ...auth,
      "GET /api/library": () => page([entry(1, { progress })]),
      "GET /api/library/stats": stats,
      "PATCH /api/library/1": () => {
        progress = 4;
        return { status: 200, body: entry(1, { progress: 4 }) };
      },
    });
    // Hold back the PATCH response so only the optimistic value can explain the new text.
    const inner = globalThis.fetch;
    vi.stubGlobal("fetch", async (req: Request) => {
      if (req.method === "PATCH") await gate;
      return inner(req);
    });
    renderApp("/watch/library");
    await userEvent.click(
      await screen.findByRole("button", { name: "Add one episode to Title 1" }),
    );
    expect(await screen.findByText("4 / 12 episodes")).toBeInTheDocument();
    expect(api.calls.some((c) => c.key === "PATCH /api/library/1")).toBe(false);
    await act(async () => release());
    await waitFor(() =>
      expect(
        api.calls.find((c) => c.key === "PATCH /api/library/1")?.body,
      ).toEqual({ progress: 4 }),
    );
    expect(screen.getByText("4 / 12 episodes")).toBeInTheDocument();
  });

  it("rolls back when the update fails", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": stats,
      "PATCH /api/library/1": {
        status: 400,
        body: { error: { message: "Progress too high" } },
      },
    });
    renderApp("/watch/library");
    await userEvent.click(
      await screen.findByRole("button", { name: "Add one episode to Title 1" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Progress too high",
    );
    await waitFor(() =>
      expect(screen.getByText("3 / 12 episodes")).toBeInTheDocument(),
    );
  });

  it("disables +1 at the known maximum but not when the total is unknown", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([
        entry(1, { progress: 12 }),
        entry(2, { progress: 5 }, { unit_count: null, title: "Open ended" }),
      ]),
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library");
    expect(
      await screen.findByRole("button", { name: "Add one episode to Title 1" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Add one episode to Open ended" }),
    ).toBeEnabled();
  });

  it("stores scores on the 0-100 scale", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": stats,
      "PATCH /api/library/1": { status: 200, body: entry(1, { score: 75 }) },
    });
    renderApp("/watch/library");
    await userEvent.selectOptions(
      await screen.findByLabelText("Score for Title 1"),
      "7.5",
    );
    await waitFor(() =>
      expect(
        api.calls.find((c) => c.key === "PATCH /api/library/1")?.body,
      ).toEqual({ score: 75 }),
    );
  });

  it("changes status from the menu", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/library": page([entry(1)]),
      "GET /api/library/stats": stats,
      "PATCH /api/library/1": {
        status: 200,
        body: entry(1, { status: "dropped" }),
      },
    });
    renderApp("/watch/library");
    await userEvent.selectOptions(
      await screen.findByLabelText("Status for Title 1"),
      "dropped",
    );
    await waitFor(() =>
      expect(
        api.calls.find((c) => c.key === "PATCH /api/library/1")?.body,
      ).toEqual({ status: "dropped" }),
    );
  });
});

describe("movies and series", () => {
  const movie = { media_type: "movie", unit_count: 1, title: "The Matrix" };

  it("shows a movie as watched / not watched and a series with its episodes", async () => {
    mockApi({
      ...auth,
      "GET /api/library": page([
        entry(1, { progress: 0, status: "planning" }, movie),
        entry(
          2,
          { progress: 1, status: "completed" },
          { ...movie, title: "Heat" },
        ),
        entry(
          3,
          { progress: 4 },
          { media_type: "series", unit_count: null, title: "Severance" },
        ),
      ]),
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library");
    await screen.findByRole("link", { name: "The Matrix" });
    expect(screen.getAllByTestId("progress").map((e) => e.textContent)).toEqual(
      ["Not watched", "Watched", "4 episodes"],
    );
  });

  it("marks a movie watched with one click and disables the button afterwards", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/library": page([
        entry(1, { progress: 0, status: "planning" }, movie),
        entry(2, { progress: 1 }, { ...movie, title: "Heat" }),
      ]),
      "GET /api/library/stats": stats,
      "PATCH /api/library/1": {
        status: 200,
        body: entry(1, { progress: 1 }, movie),
      },
    });
    renderApp("/watch/library");
    await userEvent.click(
      await screen.findByRole("button", { name: "Mark The Matrix as watched" }),
    );
    await waitFor(() =>
      expect(
        api.calls.find((c) => c.key === "PATCH /api/library/1")?.body,
      ).toEqual({ progress: 1 }),
    );
    expect(
      screen.getByRole("button", { name: "Mark Heat as watched" }),
    ).toBeDisabled();
  });
});
