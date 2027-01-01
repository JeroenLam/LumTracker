import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, mockViewport, renderApp, status, user, type Mocked } from "@/test/utils";
import { readUiModeSetting, writeUiModeSetting } from "@/ui/prefs";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const prefs = (ui_mode = "auto"): Mocked => ({ status: 200, body: { title_language: "english", ui_mode } });
const emptyLibrary = {
  "GET /api/library": { status: 200, body: { items: [], total: 0, limit: 24, offset: 0 } },
  "GET /api/library/stats": {
    status: 200,
    body: { total: 0, by_status: {}, by_type: {}, mean_score: null, minutes_watched: 0, units_consumed: {} },
  },
};

describe("layout switch", () => {
  it("renders the sidebar on a wide screen and the tab bar on a narrow one", async () => {
    mockViewport({ narrow: false });
    mockApi({ ...auth, "GET /api/me/preferences": prefs(), ...emptyLibrary });
    const wide = renderApp("/watch/library");
    const main = await screen.findByRole("navigation", { name: "Main" });
    expect(within(main).getByRole("link", { name: "Groups" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Menu" })).toBeInTheDocument();
    wide.unmount();

    mockViewport({ narrow: true });
    renderApp("/watch/library");
    const tabs = await screen.findByRole("navigation", { name: "Main" });
    expect(within(tabs).getAllByRole("link").map((l) => l.textContent)).toEqual([
      "Home",
      "Library",
      "Search",
      "Calendar",
    ]);
    expect(within(tabs).getByRole("button", { name: "More" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Menu" })).toBeNull();
    expect(within(tabs).getByRole("link", { name: "Library" })).toHaveAttribute("aria-current", "page");
  });

  it("fills the width on a touch phone laid out wide, and caps the column when forced on a desktop", async () => {
    // "Desktop site" mode: ~980px viewport on a phone-sized touch screen.
    mockViewport({ narrow: false, touch: true, screen: 412 });
    mockApi({ ...auth, "GET /api/me/preferences": prefs(), ...emptyLibrary });
    const phone = renderApp("/watch/library");
    await screen.findByRole("button", { name: "More" });
    expect(screen.getByRole("navigation", { name: "Main" }).className).not.toContain("max-w-[480px]");
    phone.unmount();

    mockViewport({ narrow: false, touch: false });
    mockApi({ ...auth, "GET /api/me/preferences": prefs("mobile"), ...emptyLibrary });
    renderApp("/watch/library");
    await screen.findByRole("button", { name: "More" }); // the forced mode arrives with the preferences
    expect(screen.getByRole("navigation", { name: "Main" }).className).toContain("max-w-[480px]");
  });

  it("fills the width when mobile is forced on any touch device, even one reporting a wide screen", async () => {
    // e.g. a phone in "Desktop site" mode that reports a desktop-sized screen
    mockViewport({ narrow: false, touch: true, screen: 980 });
    mockApi({ ...auth, "GET /api/me/preferences": prefs("mobile"), ...emptyLibrary });
    renderApp("/watch/library");
    await screen.findByRole("button", { name: "More" });
    expect(screen.getByRole("navigation", { name: "Main" }).className).not.toContain("max-w-[480px]");
  });

  it("flips when the viewport crosses the breakpoint", async () => {
    const viewport = mockViewport({ narrow: false });
    mockApi({ ...auth, "GET /api/me/preferences": prefs(), ...emptyLibrary });
    renderApp("/watch/library");
    await screen.findByRole("button", { name: "Menu" });
    viewport.set({ narrow: true });
    expect(await screen.findByRole("button", { name: "More" })).toBeInTheDocument();
    viewport.set({ narrow: false });
    expect(await screen.findByRole("button", { name: "Menu" })).toBeInTheDocument();
  });

  it("forcing mobile on a wide screen and desktop on a phone both work", async () => {
    mockViewport({ narrow: false });
    writeUiModeSetting("mobile");
    mockApi({ ...auth, "GET /api/me/preferences": prefs("mobile"), ...emptyLibrary });
    const first = renderApp("/watch/library");
    expect(await screen.findByRole("button", { name: "More" })).toBeInTheDocument();
    first.unmount();

    mockViewport({ narrow: true, touch: true });
    writeUiModeSetting("desktop");
    mockApi({ ...auth, "GET /api/me/preferences": prefs("desktop"), ...emptyLibrary });
    renderApp("/watch/library");
    expect(await screen.findByRole("button", { name: "Menu" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "More" })).toBeNull();
  });
});

describe("mobile shell", () => {
  beforeEach(() => {
    mockViewport({ narrow: true });
  });

  it("shows the page title in the top bar once, and the page heading only to screen readers", async () => {
    mockApi({ ...auth, "GET /api/me/preferences": prefs(), ...emptyLibrary });
    renderApp("/watch/library");
    await screen.findByRole("button", { name: "More" });
    expect(screen.getByRole("heading", { level: 1, name: "Library" })).toHaveClass("sr-only");
    expect(screen.getByText("Library", { selector: "header p" })).toBeInTheDocument();
  });

  it("the tab bar navigates", async () => {
    mockApi({
      ...auth,
      "GET /api/me/preferences": prefs(),
      ...emptyLibrary,
      "GET /api/calendar": { status: 200, body: { items: [] } },
    });
    const { router } = renderApp("/watch/library");
    const tabs = await screen.findByRole("navigation", { name: "Main" });
    await userEvent.click(within(tabs).getByRole("link", { name: "Calendar" }));
    expect(router.state.location.pathname).toBe("/watch/calendar");
    expect(within(tabs).getByRole("link", { name: "Calendar" })).toHaveAttribute("aria-current", "page");
    await userEvent.click(within(tabs).getByRole("link", { name: "Search" }));
    expect(router.state.location.pathname).toBe("/watch/search");
  });

  it("More opens a sheet with Groups, Discover, Stats, Wrapped and Settings, and closes on navigation", async () => {
    mockApi({ ...auth, "GET /api/me/preferences": prefs(), ...emptyLibrary, "GET /api/groups": { status: 200, body: { items: [] } } });
    const { router } = renderApp("/watch/library");
    const more = await screen.findByRole("button", { name: "More" });
    await userEvent.click(more);
    const sheet = screen.getByRole("dialog", { name: "More" });
    expect(within(sheet).getAllByRole("link").map((l) => l.textContent)).toEqual([
      "Watch",
      "Read",
      "Games",
      "Groups",
      "Discover",
      "Stats",
      "Wrapped",
      "Settings",
    ]);
    expect(within(sheet).getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("link", { name: "Groups" }));
    expect(router.state.location.pathname).toBe("/watch/groups");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    // The More tab is the active one for pages that live under it.
    expect(screen.getByRole("button", { name: "More" })).toHaveClass("text-brand-600");
  });

  it("the sheet closes with Escape, the close button and the backdrop", async () => {
    mockApi({ ...auth, "GET /api/me/preferences": prefs(), ...emptyLibrary });
    renderApp("/watch/library");
    const more = await screen.findByRole("button", { name: "More" });
    await userEvent.click(more);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(more);
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(more);
    await userEvent.click(screen.getByTestId("sheet-backdrop"));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("detail pages get a back button", async () => {
    mockApi({
      ...auth,
      "GET /api/me/preferences": prefs(),
      ...emptyLibrary,
      "GET /api/media/5": { status: 404, body: { error: { code: "not_found", message: "no" } } },
    });
    const { router } = renderApp("/watch/library");
    await screen.findByRole("button", { name: "More" });
    expect(screen.queryByRole("button", { name: "Back" })).toBeNull();
    await router.navigate("/watch/media/5");
    await userEvent.click(await screen.findByRole("button", { name: "Back" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/watch/library"));
  });

  it("the footer link switches to the desktop view and saves it", async () => {
    let saved = "auto";
    const api = mockApi({
      ...auth,
      "GET /api/me/preferences": () => prefs(saved),
      "PATCH /api/me/preferences": () => {
        saved = "desktop";
        return prefs("desktop");
      },
      ...emptyLibrary,
    });
    renderApp("/watch/library");
    await userEvent.click(await screen.findByRole("button", { name: "Switch to desktop view" }));
    expect(await screen.findByRole("button", { name: "Menu" })).toBeInTheDocument();
    expect(readUiModeSetting()).toBe("desktop");
    expect(api.calls.find((c) => c.key === "PATCH /api/me/preferences")?.body).toEqual({ ui_mode: "desktop" });
    // On a narrow screen the way back is offered on desktop too.
    await userEvent.click(await screen.findByRole("button", { name: "Switch to mobile view" }));
    expect(await screen.findByRole("button", { name: "More" })).toBeInTheDocument();
    expect(readUiModeSetting()).toBe("mobile");
  });

  it("the offline banner is shown in the mobile layout too", async () => {
    mockApi({ ...auth, "GET /api/me/preferences": prefs(), ...emptyLibrary });
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    renderApp("/watch/library");
    expect(await screen.findByText(/You are offline/)).toBeInTheDocument();
  });
});

describe("desktop shell", () => {
  it("offers no switch link on a wide screen", async () => {
    mockViewport({ narrow: false });
    mockApi({ ...auth, "GET /api/me/preferences": prefs(), ...emptyLibrary });
    renderApp("/watch/library");
    await screen.findByRole("button", { name: "Menu" });
    expect(screen.queryByRole("button", { name: /Switch to (mobile|desktop) view/ })).toBeNull();
  });
});
