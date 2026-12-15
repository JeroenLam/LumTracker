import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DEBUG_KEY, readDebug, writeDebug } from "./prefs";
import { debugReport } from "./report";
import { mockApi, mockViewport, renderApp, status, user } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const prefs = { status: 200, body: { title_language: "english", ui_mode: "auto" } };

afterEach(() => {
  window.localStorage.clear();
});

describe("debug preference", () => {
  it("defaults to off, persists, and tolerates blocked storage", () => {
    expect(readDebug()).toBe(false);
    writeDebug(true);
    expect(window.localStorage.getItem(DEBUG_KEY)).toBe("1");
    expect(readDebug()).toBe(true);
    writeDebug(false);
    expect(window.localStorage.getItem(DEBUG_KEY)).toBeNull();
    const spy = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(readDebug()).toBe(false);
    spy.mockRestore();
  });
});

describe("debug report", () => {
  it("lists the version, layout, environment and user agent", () => {
    mockViewport({ touch: true, screen: 412 });
    const lines = debugReport({ version: "1.2.3", setting: "auto", mode: "mobile", detected: "mobile" });
    expect(lines[0]).toBe("LumTracker 1.2.3");
    expect(lines[1]).toContain("setting auto");
    expect(lines.join("\n")).toContain("screen 412x906 px");
    expect(lines.join("\n")).toContain("touch-first yes");
    expect(lines.join("\n")).toContain("user agent:");
  });

  it("names the active module and the enabled ones", () => {
    const lines = debugReport({
      version: "1",
      setting: "auto",
      mode: "desktop",
      detected: "desktop",
      module: { active: "read", enabled: ["watch", "read"] },
    });
    expect(lines).toContain("module: read (enabled: watch, read)");
  });
});

describe("debug panel", () => {
  it("is hidden by default and toggled from Settings > Display", async () => {
    mockViewport({ narrow: false });
    mockApi({
      ...auth,
      "GET /api/me/preferences": prefs,
      "GET /api/version": { status: 200, body: { version: "9.9.9" } },
    });
    renderApp("/settings/general");
    const toggle = await screen.findByRole("checkbox", { name: "Debug mode" });
    expect(screen.queryByRole("complementary", { name: "Debug information" })).toBeNull();
    expect(screen.queryByText(/This browser reports/)).toBeNull();

    await userEvent.click(toggle);
    const panel = await screen.findByRole("complementary", { name: "Debug information" });
    await waitFor(() => expect(panel).toHaveTextContent("LumTracker 9.9.9"));
    expect(screen.getByText(/This browser reports/)).toBeInTheDocument();
    expect(window.localStorage.getItem(DEBUG_KEY)).toBe("1");

    await userEvent.click(screen.getByRole("button", { name: "Turn off" }));
    expect(screen.queryByRole("complementary", { name: "Debug information" })).toBeNull();
    expect(toggle).not.toBeChecked();
  });

  it("starts on when it was left on, and can collapse its details", async () => {
    writeDebug(true);
    mockViewport({ narrow: false });
    mockApi({ ...auth, "GET /api/me/preferences": prefs, "GET /api/version": { status: 200, body: { version: "1.0.0" } } });
    renderApp("/settings/general");
    const panel = await screen.findByRole("complementary", { name: "Debug information" });
    expect(panel).toHaveTextContent("user agent");
    await userEvent.click(screen.getByRole("button", { name: "Hide details" }));
    expect(panel).not.toHaveTextContent("user agent");
    act(() => writeDebug(false));
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "Debug information" })).toBeNull());
  });
});
