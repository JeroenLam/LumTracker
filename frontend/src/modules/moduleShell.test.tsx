import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { writeDebug } from "@/debug/prefs";
import { ALL_MODULES, mockApi, mockViewport, renderApp, status, user } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const modules = (hidden: string[] = []) => ({
  "GET /api/modules": { status: 200, body: ALL_MODULES.map((m) => ({ ...m, enabled: !hidden.includes(m.id) })) },
});
const empty = {
  "GET /api/home": {
    status: 200,
    body: { entry_count: 1, continue: [], planned: [], upcoming: [], new_since: { groups: [], total_units: 0, latest: null } },
  },
  "GET /api/library": { status: 200, body: { items: [], total: 0, limit: 24, offset: 0 } },
  "GET /api/library/stats": { status: 200, body: { total: 0, by_status: {}, by_type: {}, mean_score: null, minutes_watched: 0, units_consumed: {} } },
  "GET /api/games": { status: 200, body: { items: [], total: 0, limit: 24, offset: 0 } },
  "GET /api/games/plays": { status: 200, body: { items: [], total: 0, limit: 10, offset: 0 } },
  "GET /api/games/players": { status: 200, body: { items: [] } },
  "GET /api/version": { status: 200, body: { version: "9.9.9" } },
};

const bar = () => screen.findByRole("navigation", { name: "Main" });

afterEach(() => {
  localStorage.clear();
});

describe("mobile tab bar per module", () => {
  it("shows Read's own tabs under /read", async () => {
    mockViewport({ narrow: true });
    mockApi({ ...auth, ...modules(), ...empty });
    renderApp("/read/home");
    const tabs = await bar();
    expect(within(tabs).getAllByRole("link").map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
      ["Home", "/read/home"],
      ["Library", "/read/library"],
      ["Search", "/read/search"],
      ["Calendar", "/read/calendar"],
    ]);
    expect(within(tabs).getByRole("button", { name: "More" })).toBeInTheDocument();
  });

  it("shows the Games tabs under /games, with Log play", async () => {
    mockViewport({ narrow: true });
    mockApi({ ...auth, ...modules(), ...empty });
    renderApp("/games/home");
    const tabs = await bar();
    expect(within(tabs).getAllByRole("link").map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
      ["Home", "/games/home"],
      ["Games", "/games/library"],
      ["Players", "/games/players"],
      ["Log play", "/games/plays/new"],
    ]);
  });

  it("swaps the tabs when the module is switched from More", async () => {
    mockViewport({ narrow: true });
    mockApi({ ...auth, ...modules(), ...empty });
    const { router } = renderApp("/read/library");
    const tabs = await bar();
    await userEvent.click(within(tabs).getByRole("button", { name: "More" }));
    await userEvent.click(within(screen.getByRole("dialog", { name: "More" })).getByRole("link", { name: "Games" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/games/home"));
    await waitFor(() => expect(within(tabs).getByRole("link", { name: "Log play" })).toBeInTheDocument());
    expect(within(tabs).queryByRole("link", { name: "Calendar" })).toBeNull();
  });

  it("marks the tab of the current screen in the module", async () => {
    mockViewport({ narrow: true });
    mockApi({ ...auth, ...modules(), ...empty });
    renderApp("/games/players");
    const tabs = await bar();
    expect(within(tabs).getByRole("link", { name: "Players" })).toHaveAttribute("href", "/games/players");
    expect(within(tabs).getByRole("link", { name: "Players" })).toHaveAttribute("aria-current", "page");
  });
});

describe("module toggles in Settings", () => {
  it("drop a hidden module from the global search at once", async () => {
    let hidden: string[] = [];
    mockApi({
      ...auth,
      ...empty,
      "GET /api/modules": () => ({
        status: 200,
        body: ALL_MODULES.map((m) => ({ ...m, enabled: !hidden.includes(m.id) })),
      }),
      "PATCH /api/me/preferences": () => {
        hidden = ["read"];
        return { status: 200, body: { title_language: "english", ui_mode: "auto", hidden_modules: hidden } };
      },
      "GET /api/me/preferences": { status: 200, body: { title_language: "english", ui_mode: "auto", hidden_modules: [] } },
      "GET /api/sources": { status: 200, body: [] },
      "GET /api/search": { status: 200, body: { results: [], providers: [], message: null } },
    });
    renderApp("/settings/general");
    await userEvent.click(await screen.findByRole("checkbox", { name: /^Read/ }));
    await waitFor(() => expect(screen.getByRole("checkbox", { name: /^Read/ })).not.toBeChecked());

    const box = await screen.findByRole("searchbox", { name: "Search all modules" });
    await userEvent.type(box, "dune");
    expect(await screen.findByRole("region", { name: "Games" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Watch" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Read" })).toBeNull();
  });
});

describe("debug panel", () => {
  it("names the active module and the enabled ones", async () => {
    writeDebug(true);
    mockApi({ ...auth, ...modules(["games"]), ...empty });
    renderApp("/read/library");
    const panel = await screen.findByRole("complementary", { name: "Debug information" });
    expect(await within(panel).findByText("module: read (enabled: watch, read)")).toBeInTheDocument();
  });
});
