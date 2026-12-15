import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ALL_MODULES, mockApi, renderApp, status, user } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const modules = (hidden: string[] = []) => ({
  "GET /api/modules": { status: 200, body: ALL_MODULES.map((m) => ({ ...m, enabled: !hidden.includes(m.id) })) },
});

function result(over: Record<string, unknown>) {
  return {
    title: "Untitled",
    original_title: "Untitled",
    media_type: "anime",
    media_id: null,
    year: null,
    in_library: false,
    library_entry_id: null,
    sources: [],
    cover_url: null,
    ...over,
  };
}

/** `/api/search` answers each module's own results (the module is in the query). */
const searchByModule = (req: Request) => {
  const module = new URL(req.url).searchParams.get("module");
  if (module === "watch") {
    return {
      status: 200,
      body: {
        results: [
          result({ title: "Frieren", media_type: "anime", media_id: 5, year: 2023 }),
          result({ title: "Frieren: Movie", media_type: "movie", sources: [{ provider: "tmdb", external_id: "77", title: "x", url: null }], year: 2024 }),
        ],
        providers: [],
        message: null,
      },
    };
  }
  if (module === "read") {
    return {
      status: 200,
      body: {
        results: [result({ title: "Frieren manga", media_type: "manga", media_id: 8 })],
        providers: [],
        message: null,
      },
    };
  }
  return { status: 200, body: { results: [], providers: [], message: null } };
};

/** The library titles of the module asked for; none unless a test says so. */
const libraryEmpty = { "GET /api/library": { status: 200, body: { items: [], total: 0, limit: 6, offset: 0 } } };
const libraryFrieren = {
  "GET /api/library": (req: Request) =>
    new URL(req.url).searchParams.get("module") === "watch"
      ? {
          status: 200,
          body: {
            items: [
              {
                id: 1,
                status: "current",
                progress: 12,
                score: null,
                media: { id: 5, title: "Frieren", media_type: "anime", format: "tv", year: 2023, cover_url: null, genres: [], unit_count: 28 },
              },
            ],
            total: 1,
            limit: 6,
            offset: 0,
          },
        }
      : { status: 200, body: { items: [], total: 0, limit: 6, offset: 0 } },
};

const games = {
  "GET /api/games": {
    status: 200,
    body: { items: [{ id: 3, name: "Frieth Quest", year: 2015 }], total: 1, limit: 6, offset: 0 },
  },
  "GET /api/games/players": {
    status: 200,
    body: { items: [{ id: 9, name: "Frieda", play_count: 3, is_me: false }, { id: 10, name: "Ana", play_count: 1, is_me: false }] },
  },
};

/** The shell renders once the session is known, so the box is awaited. */
const getBox = () => screen.findByRole("searchbox", { name: "Search all modules" });

afterEach(() => {
  vi.unstubAllGlobals();
});

async function typeQuery(text: string) {
  const input = await getBox();
  await userEvent.click(input);
  await userEvent.type(input, text);
  // The search waits for the debounce, then the requests.
  await screen.findByRole("region", { name: "Search results" });
}

describe("global search", () => {
  it("searches every enabled module and groups the hits by module", async () => {
    mockApi({ ...auth, ...modules(), "GET /api/search": searchByModule, ...libraryEmpty, ...games });
    renderApp("/watch/search");
    await typeQuery("frie");

    const watch = await screen.findByRole("region", { name: "Watch" });
    expect(await within(watch).findByRole("link", { name: /Frieren.*2023/ })).toHaveAttribute("href", "/watch/media/5");
    // Not in the library yet: it opens the module's search for the title.
    expect(await within(watch).findByRole("link", { name: /Frieren: Movie/ })).toHaveAttribute("href", "/watch/search?q=frie");

    const read = await screen.findByRole("region", { name: "Read" });
    expect(await within(read).findByRole("link", { name: /Frieren manga/ })).toHaveAttribute("href", "/read/media/8");

    const gamesGroup = await screen.findByRole("region", { name: "Games" });
    expect(await within(gamesGroup).findByRole("link", { name: /Frieth Quest/ })).toHaveAttribute("href", "/games/3");
    expect(await within(gamesGroup).findByRole("link", { name: /Frieda/ })).toHaveAttribute("href", "/games/players");
    // Players are matched by name only.
    expect(within(gamesGroup).queryByRole("link", { name: /Ana/ })).toBeNull();

    expect(await screen.findByRole("status")).toHaveTextContent(/\d+ results/);
  });

  it("lists the library titles first, once, and links them to their page", async () => {
    mockApi({ ...auth, ...modules(), "GET /api/search": searchByModule, ...libraryFrieren, ...games });
    renderApp("/watch/search");
    await typeQuery("frie");
    const watch = await screen.findByRole("region", { name: "Watch" });
    await waitFor(() => expect(watch.querySelectorAll("a").length).toBeGreaterThan(1));
    // The provider result for the same work (media 5) is not listed twice.
    expect(watch.querySelectorAll('a[href="/watch/media/5"]')).toHaveLength(1);
    const links = Array.from(watch.querySelectorAll("a")).map((a) => a.getAttribute("href"));
    expect(links[0]).toBe("/watch/media/5");
    expect(links).toContain("/watch/search?q=frie");
  });

  it("asks each module its own search, and the games list for Games", async () => {
    const { fetchMock } = mockApi({ ...auth, ...modules(), "GET /api/search": searchByModule, ...libraryEmpty, ...games });
    renderApp("/watch/search");
    await typeQuery("frie");
    await waitFor(() => expect(screen.getByRole("region", { name: "Games" })).toBeInTheDocument());
    const urls = fetchMock.mock.calls.map((c) => new URL((c[0] as Request).url));
    const searches = urls.filter((u) => u.pathname === "/api/search");
    expect(searches.map((u) => u.searchParams.get("module")).sort()).toEqual(["read", "watch"]);
    const gameCalls = urls.filter((u) => u.pathname === "/api/games");
    expect(gameCalls.at(-1)?.searchParams.get("q")).toBe("frie");
  });

  it("leaves a hidden module out of the search", async () => {
    const { fetchMock } = mockApi({ ...auth, ...modules(["read"]), "GET /api/search": searchByModule, ...libraryEmpty, ...games });
    renderApp("/watch/search");
    await typeQuery("frie");
    await screen.findByRole("region", { name: "Games" });
    expect(screen.queryByRole("region", { name: "Read" })).toBeNull();
    const modulesAsked = fetchMock.mock.calls
      .map((c) => new URL((c[0] as Request).url))
      .filter((u) => u.pathname === "/api/search")
      .map((u) => u.searchParams.get("module"));
    expect(modulesAsked).toEqual(["watch"]);
  });

  it("does not search below two characters", async () => {
    const { fetchMock } = mockApi({ ...auth, ...modules(), "GET /api/search": searchByModule, ...libraryEmpty, ...games });
    renderApp("/watch/search");
    await userEvent.click(await getBox());
    await userEvent.type(await getBox(), "f");
    expect(screen.getByText(/Type at least 2 characters/)).toBeInTheDocument();
    expect(fetchMock.mock.calls.some((c) => new URL((c[0] as Request).url).pathname === "/api/search")).toBe(false);
  });

  it("shows a failing module's error without hiding the others", async () => {
    mockApi({
      ...auth,
      ...modules(),
      "GET /api/search": (req) =>
        new URL(req.url).searchParams.get("module") === "read"
          ? { status: 500, body: { error: { message: "boom" } } }
          : searchByModule(req),
      ...libraryEmpty,
      ...games,
    });
    renderApp("/watch/search");
    await typeQuery("frie");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not search Read");
    expect(within(await screen.findByRole("region", { name: "Watch" })).getByRole("link", { name: /Frieren.*2023/ })).toBeInTheDocument();
  });

  it("opens the first hit with Enter and closes", async () => {
    mockApi({ ...auth, ...modules(), "GET /api/search": searchByModule, ...libraryEmpty, ...games });
    const { router } = renderApp("/watch/search");
    await typeQuery("frie");
    await screen.findByRole("link", { name: /Frieren.*2023/ });
    await userEvent.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe("/watch/media/5");
    await waitFor(() => expect(screen.queryByRole("region", { name: "Search results" })).toBeNull());
  });
});

describe("global search keyboard", () => {
  it("focuses the box with / from anywhere that is not a text field", async () => {
    mockApi({ ...auth, ...modules(), "GET /api/search": searchByModule, ...libraryEmpty, ...games });
    renderApp("/watch/search");
    await screen.findByRole("heading", { name: "Search" });
    await act(async () => {
      fireEvent.keyDown(document.body, { key: "/" });
    });
    expect(await getBox()).toHaveFocus();
  });

  it("does not take the / when typing in another field", async () => {
    mockApi({ ...auth, ...modules(), "GET /api/search": searchByModule, ...libraryEmpty, ...games });
    renderApp("/watch/search");
    const field = await screen.findByLabelText("Search for a title");
    field.focus();
    await userEvent.keyboard("/");
    expect(field).toHaveValue("/");
    expect(await getBox()).not.toHaveFocus();
  });

  it("moves between results with the arrow keys, back to the box, and closes with Escape", async () => {
    mockApi({ ...auth, ...modules(), "GET /api/search": searchByModule, ...libraryEmpty, ...games });
    renderApp("/watch/search");
    await typeQuery("frie");
    await screen.findByRole("link", { name: /Frieda/ });
    (await getBox()).focus();

    await userEvent.keyboard("{ArrowDown}");
    const hits = Array.from(document.querySelectorAll<HTMLAnchorElement>("a[data-global-hit]"));
    expect(hits.length).toBeGreaterThanOrEqual(4);
    expect(hits[0]).toHaveFocus();

    await userEvent.keyboard("{ArrowDown}");
    expect(hits[1]).toHaveFocus();
    await userEvent.keyboard("{ArrowUp}");
    expect(hits[0]).toHaveFocus();
    await userEvent.keyboard("{ArrowUp}");
    expect(await getBox()).toHaveFocus();

    await userEvent.keyboard("{ArrowDown}");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("region", { name: "Search results" })).toBeNull();
    expect(await getBox()).toHaveFocus();
  });

  it("clears the text with a second Escape and leaves the box", async () => {
    mockApi({ ...auth, ...modules(), "GET /api/search": searchByModule, ...libraryEmpty, ...games });
    renderApp("/watch/search");
    await typeQuery("frie");
    await userEvent.keyboard("{Escape}");
    expect(await getBox()).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(await getBox()).not.toHaveFocus();
    expect(await getBox()).toHaveValue("");
  });
});
