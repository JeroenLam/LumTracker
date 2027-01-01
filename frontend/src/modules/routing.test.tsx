import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ALL_MODULES, mockApi, mockViewport, renderApp, status, user } from "@/test/utils";
import { LAST_MODULE_KEY, readLastModule, writeLastModule } from "./last";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const home = {
  "GET /api/home": {
    status: 200,
    body: {
      entry_count: 1,
      continue: [],
      new_since: { groups: [], total_units: 0, latest: null },
      upcoming: [],
      planned: [],
    },
  },
};
const page = { items: [], total: 0, limit: 50, offset: 0 };
const gamesEmpty = {
  "GET /api/games": { status: 200, body: page },
  "GET /api/games/plays": { status: 200, body: page },
  "GET /api/games/players": { status: 200, body: { items: [] } },
};
const library = {
  "GET /api/library": { status: 200, body: { items: [], total: 0, limit: 24, offset: 0 } },
  "GET /api/library/stats": {
    status: 200,
    body: { total: 0, by_status: {}, by_type: {}, mean_score: null, minutes_watched: 0, units_consumed: {} },
  },
};
const modules = (hidden: string[] = []) => ({
  "GET /api/modules": {
    status: 200,
    body: ALL_MODULES.map((m) => ({ ...m, enabled: !hidden.includes(m.id) })),
  },
});
const media = (id: number, media_type: string) => ({
  [`GET /api/media/${id}`]: {
    status: 200,
    body: {
      id,
      title: `Work ${id}`,
      original_title: `Work ${id}`,
      media_type,
      format: null,
      release_status: "finished",
      description: null,
      start_date: null,
      end_date: null,
      season: null,
      season_year: null,
      unit_count: null,
      latest_chapter: null,
      latest_chapter_source: null,
      latest_chapter_at: null,
      volume_count: null,
      unit_duration_minutes: null,
      country_of_origin: null,
      is_adult: false,
      average_score: null,
      metadata_refreshed_at: null,
      units_refreshed_at: null,
      titles: [],
      tags: [],
      genres: [],
      credits: [],
      images: [],
      external_ids: [],
      units: [],
      relations: [],
      library_entry_id: null,
    },
  },
});

const sidebar = () => screen.findByRole("navigation", { name: "Main" });
const switcher = () => screen.findByRole("navigation", { name: "Modules" });

describe("old URLs redirect into a module", () => {
  it.each([
    ["/", "/watch/home"],
    ["/home", "/watch/home"],
    ["/library", "/watch/library"],
    ["/search", "/watch/search"],
    ["/discover", "/watch/discover"],
    ["/calendar", "/watch/calendar"],
    ["/stats", "/watch/stats"],
    ["/groups", "/watch/groups"],
  ])("%s goes to %s, keeping query string and hash", async (from, to) => {
    mockApi({ ...auth, ...home, ...library, "GET /api/groups": { status: 200, body: { items: [] } } });
    const { router } = renderApp(`${from}${from === "/" ? "" : "?q=x&status=paused#top"}`);
    await waitFor(() => expect(router.state.location.pathname).toBe(to));
    if (from !== "/") {
      expect(router.state.location.search).toBe("?q=x&status=paused");
      expect(router.state.location.hash).toBe("#top");
    }
  });

  it("sends /groups/:id to the group page of the module", async () => {
    mockApi({ ...auth, "GET /api/groups/3": { status: 404, body: { error: { message: "no" } } } });
    const { router } = renderApp("/groups/3");
    await waitFor(() => expect(router.state.location.pathname).toBe("/watch/groups/3"));
  });

  it("uses the module the user was last in", async () => {
    writeLastModule("read");
    mockApi({ ...auth, ...library });
    const { router } = renderApp("/library?type=manga");
    await waitFor(() => expect(router.state.location.pathname).toBe("/read/library"));
    expect(router.state.location.search).toBe("?type=manga");
  });

  it("opens the first enabled module when the remembered one is hidden", async () => {
    writeLastModule("watch");
    mockApi({ ...auth, ...modules(["watch"]), ...library });
    const { router } = renderApp("/library");
    await waitFor(() => expect(router.state.location.pathname).toBe("/read/library"));
  });

  it("sends /media/:id to the module of the media's type, after a brief loading state", async () => {
    mockApi({ ...auth, ...media(7, "manga"), ...media(8, "movie"), "GET /api/library/42": { status: 404, body: {} } });
    const first = renderApp("/media/7?tab=x#units");
    expect(await screen.findByText("Opening")).toBeInTheDocument();
    await waitFor(() => expect(first.router.state.location.pathname).toBe("/read/media/7"));
    expect(first.router.state.location.search).toBe("?tab=x");
    expect(first.router.state.location.hash).toBe("#units");
    expect(await screen.findByRole("heading", { name: "Work 7" })).toBeInTheDocument();
    first.unmount();

    const second = renderApp("/media/8");
    await waitFor(() => expect(second.router.state.location.pathname).toBe("/watch/media/8"));
  });

  it("keeps an unknown media id on the not-found page of the default module", async () => {
    mockApi({ ...auth, "GET /api/media/404": { status: 404, body: { error: { message: "nope" } } } });
    const { router } = renderApp("/media/404");
    await waitFor(() => expect(router.state.location.pathname).toBe("/watch/media/404"));
    expect(await screen.findByText("Not found")).toBeInTheDocument();
  });

  it("moves a media page opened under the wrong module to the owning one", async () => {
    mockApi({ ...auth, ...media(7, "manga") });
    const { router } = renderApp("/watch/media/7");
    await waitFor(() => expect(router.state.location.pathname).toBe("/read/media/7"));
  });

  it("keeps global pages where they are", async () => {
    mockApi({ ...auth, "GET /api/automation/rules": { status: 200, body: [] } });
    const { router } = renderApp("/settings/automation");
    expect(await screen.findByRole("navigation", { name: "Settings sections" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/automation");
  });

  it("opens each module's home from its bare base path", async () => {
    mockApi({ ...auth, ...home });
    const { router } = renderApp("/read");
    await waitFor(() => expect(router.state.location.pathname).toBe("/read/home"));
  });
});

describe("module routes", () => {
  it("opens the Games home with its own navigation", async () => {
    mockApi({ ...auth, ...gamesEmpty });
    renderApp("/games");
    expect(await screen.findByRole("heading", { name: "Home" })).toBeInTheDocument();
    expect(await screen.findByText(/No plays yet/)).toBeInTheDocument();
    const nav = await sidebar();
    expect(within(nav).getAllByRole("link").map((l) => l.textContent)).toEqual([
      "Home",
      "Games",
      "Players",
      "Log play",
      "Stats",
      "Wrapped",
      "Settings",
    ]);
  });

  it("gives Read the same screens as Watch, with its own links", async () => {
    mockApi({ ...auth, ...home });
    renderApp("/read/home");
    const nav = await sidebar();
    expect(within(nav).getAllByRole("link").map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
      ["Home", "/read/home"],
      ["Library", "/read/library"],
      ["Groups", "/read/groups"],
      ["Search", "/read/search"],
      ["Discover", "/read/discover"],
      ["Calendar", "/read/calendar"],
      ["Stats", "/read/stats"],
      ["Wrapped", "/wrapped"],
      ["Settings", "/settings"],
    ]);
  });

  it("links an empty library to the search of the same module", async () => {
    mockApi({ ...auth, ...library });
    renderApp("/read/library");
    expect(await screen.findByRole("link", { name: "Search for something to add" })).toHaveAttribute("href", "/read/search");
  });

  it("remembers the module that was opened", async () => {
    mockApi({ ...auth, ...library });
    renderApp("/read/library");
    await waitFor(() => expect(readLastModule()).toBe("read"));
    expect(window.localStorage.getItem(LAST_MODULE_KEY)).toBe("read");
  });
});

describe("module requests", () => {
  const urlsOf = (fetchMock: { mock: { calls: unknown[][] } }, path: string) =>
    fetchMock.mock.calls.map((c) => new URL((c[0] as Request).url)).filter((u) => u.pathname === path);

  it("sends the module with the library list and its stats", async () => {
    const { fetchMock } = mockApi({ ...auth, ...library });
    renderApp("/read/library");
    await screen.findByRole("tablist", { name: "Status" });
    await waitFor(() => expect(urlsOf(fetchMock, "/api/library/stats")).not.toHaveLength(0));
    expect(urlsOf(fetchMock, "/api/library").every((u) => u.searchParams.get("module") === "read")).toBe(true);
    expect(urlsOf(fetchMock, "/api/library/stats").every((u) => u.searchParams.get("module") === "read")).toBe(true);
  });

  it("sends the module with home, calendar and discover", async () => {
    const { fetchMock } = mockApi({
      ...auth,
      ...home,
      "GET /api/calendar": { status: 200, body: { start: "", end: "", items: [] } },
      "GET /api/feed/new": { status: 200, body: { since: "", groups: [], total_units: 0, latest: null } },
      "GET /api/discover": { status: 200, body: { kind: "seasonal", results: [], providers: [] } },
    });
    const first = renderApp("/read/home");
    await screen.findByRole("heading", { name: "Home" });
    expect(urlsOf(fetchMock, "/api/home").at(-1)?.searchParams.get("module")).toBe("read");
    first.unmount();
    const second = renderApp("/read/calendar");
    await waitFor(() => expect(urlsOf(fetchMock, "/api/calendar")).not.toHaveLength(0));
    expect(urlsOf(fetchMock, "/api/calendar").at(-1)?.searchParams.get("module")).toBe("read");
    expect(urlsOf(fetchMock, "/api/feed/new").at(-1)?.searchParams.get("module")).toBe("read");
    second.unmount();
    mockApi({ ...auth, ...library, ...gamesEmpty });
    renderApp("/games/home");
    await screen.findByRole("heading", { name: "Home" });
  });

  it("keeps the caches of two modules apart", async () => {
    mockApi({ ...auth, ...library });
    const { client, router } = renderApp("/watch/library");
    await screen.findByRole("tablist", { name: "Status" });
    await router.navigate("/read/library");
    await waitFor(() => {
      const keys = client.getQueryCache().findAll({ queryKey: ["library", "list"] }).map((q) => JSON.stringify(q.queryKey));
      expect(keys.some((k) => k.includes('"module":"watch"'))).toBe(true);
      expect(keys.some((k) => k.includes('"module":"read"'))).toBe(true);
    });
  });
});

describe("module switcher", () => {
  it("lists the enabled modules in the sidebar and marks the current one", async () => {
    mockApi({ ...auth, ...library });
    renderApp("/watch/library");
    const nav = await switcher();
    expect(within(nav).getAllByRole("link").map((l) => l.textContent)).toEqual(["Watch", "Read", "Games"]);
    expect(within(nav).getByRole("link", { name: "Watch" })).toHaveAttribute("aria-current", "true");
    expect(within(nav).getByRole("link", { name: "Read" })).not.toHaveAttribute("aria-current");
  });

  it("opens the home of the other module and remembers it", async () => {
    mockApi({ ...auth, ...library });
    const { router } = renderApp("/watch/library");
    const nav = await switcher();
    await userEvent.click(within(nav).getByRole("link", { name: "Read" }));
    expect(router.state.location.pathname).toBe("/read/home");
    await waitFor(() => expect(readLastModule()).toBe("read"));
    expect(within(await sidebar()).getByRole("link", { name: "Library" })).toHaveAttribute("href", "/read/library");
    await userEvent.click(within(nav).getByRole("link", { name: "Games" }));
    expect(router.state.location.pathname).toBe("/games/home");
  });

  it("is also on global pages, opening the module's home or the same screen", async () => {
    writeLastModule("read");
    mockApi({ ...auth, "GET /api/me/preferences": { status: 200, body: { title_language: "english", hidden_modules: [] } }, "GET /api/sources": { status: 200, body: [] } });
    renderApp("/settings/general");
    const nav = await switcher();
    expect(within(nav).getByRole("link", { name: "Read" })).toHaveAttribute("aria-current", "true");
    expect(within(nav).getByRole("link", { name: "Watch" })).toHaveAttribute("href", "/watch/home");
  });

  it("lives in the More sheet on mobile", async () => {
    mockViewport({ narrow: true });
    mockApi({ ...auth, ...library });
    const { router } = renderApp("/watch/library");
    const tabs = await sidebar();
    expect(within(tabs).getByRole("link", { name: "Library" })).toHaveAttribute("href", "/watch/library");
    await userEvent.click(within(tabs).getByRole("button", { name: "More" }));
    const sheet = screen.getByRole("dialog", { name: "More" });
    await userEvent.click(within(sheet).getByRole("link", { name: "Read" }));
    expect(router.state.location.pathname).toBe("/read/home");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(within(await sidebar()).getByRole("link", { name: "Library" })).toHaveAttribute("href", "/read/library");
  });

  it("is left out when only one module is enabled", async () => {
    mockApi({ ...auth, ...modules(["read", "games"]), ...library });
    renderApp("/watch/library");
    await sidebar();
    await waitFor(() => expect(screen.queryByRole("navigation", { name: "Modules" })).toBeNull());
  });
});

describe("hidden modules", () => {
  it("are not listed in the switcher", async () => {
    mockApi({ ...auth, ...modules(["games"]), ...library });
    renderApp("/watch/library");
    const nav = await switcher();
    await waitFor(() => expect(within(nav).getAllByRole("link").map((l) => l.textContent)).toEqual(["Watch", "Read"]));
  });

  it("redirect their URLs to the first enabled module", async () => {
    mockApi({ ...auth, ...modules(["watch"]), ...library });
    const { router } = renderApp("/watch/library?type=manga");
    await waitFor(() => expect(router.state.location.pathname).toBe("/read/library"));
    expect(router.state.location.search).toBe("?type=manga");
    await router.navigate("/watch/media/5");
    await waitFor(() => expect(router.state.location.pathname).toBe("/read/home"));
  });

  it("do not become the remembered module", async () => {
    mockApi({ ...auth, ...modules(["games"]), ...library });
    renderApp("/games/home");
    await waitFor(() => expect(screen.queryByRole("heading", { name: "Games" })).toBeNull());
    expect(readLastModule()).not.toBe("games");
  });
});
