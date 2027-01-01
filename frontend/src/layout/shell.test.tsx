import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NAV_ITEMS, SETTINGS_TABS } from "@/navigation";
import { mockApi, renderApp, status, user } from "@/test/utils";

const admin = { "GET /api/auth/status": status({ authenticated: true, user }) };
const member = { "GET /api/auth/status": status({ authenticated: true, user: { ...user, is_admin: false } }) };
const general = {
  "GET /api/me/preferences": { status: 200, body: { title_language: "english" } },
  "GET /api/sources": { status: 200, body: [] },
};
const rules = { "GET /api/automation/rules": { status: 200, body: [] } };

afterEach(() => vi.unstubAllGlobals());

describe("navigation model", () => {
  it("has icons, groups and no moved pages", () => {
    expect(NAV_ITEMS.every((i) => i.icon && (i.group === "primary" || i.group === "bottom"))).toBe(true);
    expect(NAV_ITEMS.filter((i) => i.group === "bottom").map((i) => i.label)).toEqual(["Settings"]);
    const labels = NAV_ITEMS.map((i) => i.label);
    for (const gone of ["Automation", "Import / export", "Integrations"]) expect(labels).not.toContain(gone);
    expect(SETTINGS_TABS.find((t) => t.label === "Integrations")?.adminOnly).toBe(true);
  });
});

describe("sidebar", () => {
  it("lists the primary entries with Settings last and marks the active one", async () => {
    mockApi({ ...admin, "GET /api/home": { status: 200, body: {} } });
    renderApp("/watch/stats");
    const nav = await screen.findByRole("navigation", { name: "Main" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual([
      "Home", "Library", "Groups", "Search", "Discover", "Calendar", "Stats", "Wrapped", "Settings",
    ]);
    expect(within(nav).getByRole("link", { name: "Stats" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Home" })).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("main")).toBeInTheDocument();
  });

  it("keeps Settings active on every settings tab", async () => {
    mockApi({ ...admin, ...rules });
    renderApp("/settings/automation");
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Settings" })).toHaveAttribute("aria-current", "page");
  });
});

describe("mobile menu", () => {
  it("opens from the hamburger and closes on Escape, overlay and navigation", async () => {
    mockApi({ ...admin, ...rules, ...general });
    renderApp("/settings/general");
    const u = userEvent.setup();
    const button = await screen.findByRole("button", { name: "Menu" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(button).toHaveAttribute("aria-controls", "app-sidebar");
    expect(document.getElementById("app-sidebar")).toContainElement(screen.getByRole("navigation", { name: "Main" }));

    await u.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    await u.keyboard("{Escape}");
    expect(button).toHaveAttribute("aria-expanded", "false");

    await u.click(button);
    await u.click(screen.getByTestId("sidebar-overlay"));
    expect(button).toHaveAttribute("aria-expanded", "false");

    await u.click(button);
    await u.click(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Settings" }));
    expect(button).toHaveAttribute("aria-expanded", "false");
  });
});

describe("settings tabs", () => {
  it("redirects /settings to General and marks the active tab", async () => {
    mockApi({ ...admin, ...general });
    const { router } = renderApp("/settings");
    const tabs = await screen.findByRole("navigation", { name: "Settings sections" });
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings/general"));
    expect(within(tabs).getAllByRole("link").map((l) => l.textContent)).toEqual([
      "General", "Sources", "Automation", "Import / export", "Integrations",
    ]);
    await waitFor(() =>
      expect(within(tabs).getByRole("link", { name: "General" })).toHaveAttribute("aria-current", "page"),
    );
    expect(within(tabs).getByRole("link", { name: "Automation" })).not.toHaveAttribute("aria-current");
  });

  it("hides Integrations from non-admins", async () => {
    mockApi({ ...member, ...general });
    renderApp("/settings/general");
    const tabs = await screen.findByRole("navigation", { name: "Settings sections" });
    expect(within(tabs).queryByRole("link", { name: "Integrations" })).not.toBeInTheDocument();
  });

  it.each([
    ["/automation", "/settings/automation"],
    ["/automation?x=1#top", "/settings/automation?x=1#top"],
    ["/import-export", "/settings/import-export"],
    ["/import-export?a=b", "/settings/import-export?a=b"],
  ])("redirects old URL %s to %s", async (from, to) => {
    mockApi({ ...admin, ...rules });
    const { router } = renderApp(from);
    await screen.findByRole("navigation", { name: "Settings sections" });
    const loc = router.state.location;
    expect(loc.pathname + loc.search + loc.hash).toBe(to);
  });

  it("deep-links to a tab", async () => {
    mockApi({ ...admin, ...rules });
    renderApp("/settings/automation");
    expect(await screen.findByRole("heading", { name: "Automation" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Automation" })).toHaveAttribute("aria-current", "page");
  });
});
