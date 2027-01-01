import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ALL_MODULES, mockApi, renderApp, status, user } from "@/test/utils";
import { readLastModule, writeLastModule } from "@/modules/last";
import { START_PAGE_KEY } from "@/modules/startPage";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const prefs = {
  "GET /api/me/preferences": { status: 200, body: { title_language: "english", hidden_modules: [] } },
  "GET /api/sources": { status: 200, body: [] },
};
const modules = (hidden: string[] = []) => ({
  "GET /api/modules": { status: 200, body: ALL_MODULES.map((m) => ({ ...m, enabled: !hidden.includes(m.id) })) },
});

function media(id: number, media_type: string, over: Record<string, unknown> = {}) {
  return {
    id,
    title: `Title ${id}`,
    original_title: `Original ${id}`,
    media_type,
    cover_url: null,
    genres: [],
    format: null,
    release_status: "releasing",
    unit_count: media_type === "book" ? 340 : 12,
    units_out: null,
    volume_count: null,
    year: 2021,
    authors: [],
    ...over,
  };
}

function entry(id: number, media_type: string, status_: string, progress: number, over: Record<string, unknown> = {}) {
  return {
    id,
    status: status_,
    progress,
    progress_volumes: null,
    score: null,
    notes: null,
    repeat_count: 0,
    started_on: null,
    completed_on: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    seasons: [],
    behind: 0,
    media: media(100 + id, media_type),
    ...over,
  };
}

const page = (items: unknown[]) => ({ items, total: items.length, limit: 24, offset: 0 });

/** `/api/home` answers per module: the reading (Read) and the watching (Watch) of the test library. */
const homeByModule = (req: Request) => {
  const module = new URL(req.url).searchParams.get("module");
  const base = { new_since: { groups: [], total_units: 0, latest: null }, upcoming: [] };
  if (module === "read") {
    return {
      status: 200,
      body: {
        ...base,
        entry_count: 3,
        continue: [
          {
            entry: entry(1, "book", "current", 12),
            next_unit: null,
            next_progress: 13,
            behind: 0,
          },
        ],
        planned: [entry(2, "book", "planning", 0), entry(3, "manga", "planning", 0)],
      },
    };
  }
  return {
    status: 200,
    body: {
      ...base,
      entry_count: 2,
      continue: [
        {
          entry: entry(9, "series", "current", 4),
          next_unit: { unit_id: 1, kind: "episode", season_number: 1, number: 5, title: null, released_at: "2026-01-01T00:00:00Z" },
          next_progress: 5,
          behind: 0,
        },
      ],
      planned: [],
    },
  };
};

/** Counts per module (`GET /api/library/stats?module=`). */
const statsByModule = (req: Request) => {
  const module = new URL(req.url).searchParams.get("module");
  const counts = module === "read" ? { total: 2, current: 1 } : { total: 3, current: 1 };
  return {
    status: 200,
    body: { total: counts.total, by_status: { current: counts.current }, by_type: {}, mean_score: null, minutes_watched: 0, units_consumed: {} },
  };
};

const games = {
  "GET /api/games": { status: 200, body: { items: [], total: 4, limit: 1, offset: 0 } },
  "GET /api/games/players": { status: 200, body: { items: [{ id: 1, name: "Ana", play_count: 2, is_me: false, colour: null, archived: false, created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" }] } },
  "GET /api/games/plays": {
    status: 200,
    body: {
      items: [{ id: 7, game_id: 3, game_name: "Catan", played_at: "2026-12-10T19:00:00Z", results: [], winners: [], cooperative: false, duration_minutes: null, location: null, notes: null, created_at: "2026-12-10T19:00:00Z", updated_at: "2026-12-10T19:00:00Z" }],
      total: 7,
      limit: 1,
      offset: 0,
    },
  },
};

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("Read home", () => {
  it("shows what you are reading with page progress, want to read and recently finished", async () => {
    mockApi({
      ...auth,
      ...modules(),
      "GET /api/home": homeByModule,
      "GET /api/library": {
        status: 200,
        body: page([entry(5, "book", "completed", 300, { completed_on: "2026-11-02", score: 8 })]),
      },
    });
    renderApp("/read/home");
    const reading = await screen.findByRole("region", { name: "Reading now" });
    expect(within(reading).getByRole("heading", { name: "Reading now" })).toBeInTheDocument();
    expect(within(reading).getByTestId("page-progress")).toHaveTextContent("Page 12 of 340");
    expect(within(reading).getByTestId("next-label")).toHaveTextContent("Page 13");

    const want = screen.getByRole("region", { name: "Want to read" });
    expect(within(want).getByRole("link", { name: "Title 102" })).toHaveAttribute("href", "/read/media/102");
    expect(within(want).getByRole("link", { name: "Title 103" })).toHaveAttribute("href", "/read/media/103");

    const finished = screen.getByRole("region", { name: "Recently finished" });
    expect(within(finished).getByRole("link", { name: "Title 105" })).toHaveAttribute("href", "/read/media/105");
    expect(within(finished).getByText("Score 8")).toBeInTheDocument();
  });

  it("splits reading now into Manga and Books, in that order", async () => {
    mockApi({
      ...auth,
      ...modules(),
      "GET /api/home": (req: Request) => {
        if (new URL(req.url).searchParams.get("module") !== "read") return homeByModule(req);
        return {
          status: 200,
          body: {
            new_since: { groups: [], total_units: 0, latest: null },
            upcoming: [],
            entry_count: 3,
            continue: [
              { entry: entry(1, "book", "current", 12), next_unit: null, next_progress: 13, behind: 0 },
              { entry: entry(4, "manga", "current", 3), next_unit: null, next_progress: 4, behind: 0 },
            ],
            planned: [],
          },
        };
      },
      "GET /api/library": { status: 200, body: page([]) },
    });
    renderApp("/read/home");
    const reading = await screen.findByRole("region", { name: "Reading now" });
    const headings = within(reading).getAllByRole("heading", { level: 3 });
    expect(headings.map((h) => h.textContent)).toEqual(["Manga (1)", "Books (1)"]);
    const manga = within(reading).getByRole("region", { name: "Manga (1)" });
    expect(within(manga).getByRole("link", { name: "Title 104" })).toHaveAttribute("href", "/read/media/104");
    const books = within(reading).getByRole("region", { name: "Books (1)" });
    expect(within(books).getByRole("link", { name: "Title 101" })).toHaveAttribute("href", "/read/media/101");
  });

  it("advances a book by one page from the reading card", async () => {
    const { fetchMock } = mockApi({
      ...auth,
      ...modules(),
      "GET /api/home": homeByModule,
      "GET /api/library": { status: 200, body: page([]) },
      "PATCH /api/library/1": { status: 200, body: entry(1, "book", "current", 13) },
    });
    renderApp("/read/home");
    await userEvent.click(await screen.findByRole("button", { name: /Mark Page 13 of Title 101/ }));
    await waitFor(() => {
      const patch = fetchMock.mock.calls.find((c) => (c[0] as Request).method === "PATCH");
      expect(patch).toBeDefined();
    });
  });

  it("asks only the Read module for its home and stats", async () => {
    const { fetchMock } = mockApi({
      ...auth,
      ...modules(),
      "GET /api/home": homeByModule,
      "GET /api/library": { status: 200, body: page([]) },
    });
    renderApp("/read/home");
    await screen.findByRole("region", { name: "Reading now" });
    const homeCalls = fetchMock.mock.calls
      .map((c) => new URL((c[0] as Request).url))
      .filter((u) => u.pathname === "/api/home");
    expect(homeCalls.length).toBeGreaterThan(0);
    expect(homeCalls.every((u) => u.searchParams.get("module") === "read")).toBe(true);
  });

  it("points an empty Read module at adding something to read", async () => {
    mockApi({
      ...auth,
      ...modules(),
      "GET /api/home": { status: 200, body: { entry_count: 0, continue: [], planned: [], upcoming: [], new_since: { groups: [], total_units: 0, latest: null } } },
      "GET /api/library": { status: 200, body: page([]) },
    });
    renderApp("/read/home");
    expect(await screen.findByRole("link", { name: "Add something" })).toHaveAttribute("href", "/read/search");
  });
});

describe("home aliases and the watch home", () => {
  it("sends /home to the last module's home", async () => {
    writeLastModule("read");
    mockApi({ ...auth, ...modules(), "GET /api/home": homeByModule, "GET /api/library": { status: 200, body: page([]) } });
    const { router } = renderApp("/home");
    await waitFor(() => expect(router.state.location.pathname).toBe("/read/home"));
  });

  it("sends /home to the Watch home when no module was used before", async () => {
    mockApi({ ...auth, ...modules(), "GET /api/home": homeByModule });
    const { router } = renderApp("/home");
    await waitFor(() => expect(router.state.location.pathname).toBe("/watch/home"));
  });

  it("keeps the Watch home to Watch titles", async () => {
    const { fetchMock } = mockApi({ ...auth, ...modules(), "GET /api/home": homeByModule });
    renderApp("/watch/home");
    await screen.findByRole("heading", { name: "Continue" });
    const homeCalls = fetchMock.mock.calls
      .map((c) => new URL((c[0] as Request).url))
      .filter((u) => u.pathname === "/api/home");
    expect(homeCalls.every((u) => u.searchParams.get("module") === "watch")).toBe(true);
  });

  it("opens the Games home with a log action and the same page title as the other homes", async () => {
    mockApi({ ...auth, ...modules(), ...games });
    renderApp("/games/home");
    expect(await screen.findByRole("heading", { name: "Home" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Log a play" })).toHaveAttribute("href", "/games/plays/new");
  });
});

describe("hub", () => {
  it("shows one card per enabled module with its counts and what is in progress", async () => {
    mockApi({
      ...auth,
      ...modules(),
      "GET /api/home": homeByModule,
      "GET /api/library/stats": statsByModule,
      ...games,
    });
    renderApp("/hub");
    const watch = await screen.findByTestId("hub-card-watch");
    expect(within(watch).getByTestId("hub-total")).toHaveTextContent("3");
    expect(watch).toHaveTextContent("Watching now: Title 109");
    expect(within(watch).getByRole("link", { name: "Watch" })).toHaveAttribute("href", "/watch/home");

    const read = screen.getByTestId("hub-card-read");
    expect(within(read).getByTestId("hub-total")).toHaveTextContent("2");
    expect(read).toHaveTextContent("Reading now: Title 101");
    expect(within(read).getByRole("link", { name: "Open Read" })).toHaveAttribute("href", "/read/home");

    const gamesCard = screen.getByTestId("hub-card-games");
    expect(within(gamesCard).getByTestId("hub-games")).toHaveTextContent("4");
    expect(within(gamesCard).getByTestId("hub-players")).toHaveTextContent("1");
    expect(within(gamesCard).getByTestId("hub-plays")).toHaveTextContent("7");
    expect(gamesCard).toHaveTextContent("Last play: Catan");
  });

  it("leaves a module out of the hub when the user hid it", async () => {
    mockApi({
      ...auth,
      ...modules(["read"]),
      "GET /api/home": homeByModule,
      "GET /api/library/stats": statsByModule,
      ...games,
    });
    renderApp("/hub");
    await screen.findByTestId("hub-card-watch");
    expect(screen.queryByTestId("hub-card-read")).toBeNull();
    expect(screen.getByTestId("hub-card-games")).toBeInTheDocument();
  });

  it("opens the one module left when only one is enabled", async () => {
    mockApi({ ...auth, ...modules(["watch", "read"]), ...games, "GET /api/home": homeByModule });
    const { router } = renderApp("/hub");
    await waitFor(() => expect(router.state.location.pathname).toBe("/games/home"));
  });
});

describe("start page", () => {
  it("opens the hub at / once the user chose it", async () => {
    localStorage.setItem(START_PAGE_KEY, "hub");
    mockApi({ ...auth, ...modules(), ...games, "GET /api/home": homeByModule, "GET /api/library/stats": statsByModule });
    const { router } = renderApp("/");
    await waitFor(() => expect(router.state.location.pathname).toBe("/hub"));
    expect(await screen.findByRole("heading", { name: "Hub" })).toBeInTheDocument();
  });

  it("keeps the last module's home at / by default", async () => {
    writeLastModule("read");
    mockApi({ ...auth, ...modules(), ...games, "GET /api/home": homeByModule, "GET /api/library": { status: 200, body: page([]) } });
    const { router } = renderApp("/");
    await waitFor(() => expect(router.state.location.pathname).toBe("/read/home"));
    expect(readLastModule()).toBe("read");
  });

  it("is chosen in Settings > General and then applies at /", async () => {
    mockApi({ ...auth, ...prefs, ...modules(), ...games });
    renderApp("/settings/general");
    const hub = await screen.findByRole("radio", { name: /Hub/ });
    await userEvent.click(hub);
    expect(localStorage.getItem(START_PAGE_KEY)).toBe("hub");
    expect(screen.getByRole("radio", { name: /Hub/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /Last module/ })).not.toBeChecked();
  });

  it("is not offered with one module visible", async () => {
    mockApi({ ...auth, ...prefs, ...modules(["watch", "read"]), ...games });
    renderApp("/settings/general");
    expect(await screen.findByText(/Show another module to choose the hub/)).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: /Hub/ })).toBeNull();
  });
});
