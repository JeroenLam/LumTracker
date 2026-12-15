import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, mockViewport, renderApp, status, user } from "@/test/utils";
import { detectMode } from "./detect";
import { readUiModeSetting, writeUiModeSetting } from "./prefs";
import { UiModeProvider } from "./UiModeProvider";
import { useUiMode } from "./useUiMode";

function Probe() {
  const { mode, setting, detected, setSetting } = useUiMode();
  return (
    <div>
      <p data-testid="probe">{`${mode}|${setting}|${detected}`}</p>
      <button onClick={() => setSetting("desktop")}>desktop</button>
    </div>
  );
}

const probe = () => screen.getByTestId("probe").textContent;
const renderProbe = () =>
  render(
    <UiModeProvider>
      <Probe />
    </UiModeProvider>,
  );

describe("detection", () => {
  it("is desktop on a wide, hover-capable screen", () => {
    mockViewport({ narrow: false, touch: false });
    expect(detectMode()).toBe("desktop");
    renderProbe();
    expect(probe()).toBe("desktop|auto|desktop");
  });

  it("is mobile on a narrow viewport", () => {
    mockViewport({ narrow: true });
    renderProbe();
    expect(probe()).toBe("mobile|auto|mobile");
    expect(document.documentElement.dataset.uiMode).toBe("mobile");
  });

  it("is mobile on a touch-first device even when the viewport is wide", () => {
    mockViewport({ narrow: false, touch: true });
    renderProbe();
    expect(probe()).toBe("mobile|auto|mobile");
  });

  it("keeps a touch phone on mobile when the page is laid out wide (Desktop site mode)", () => {
    mockViewport({ narrow: false, touch: true, screen: 412 });
    renderProbe();
    expect(probe()).toBe("mobile|auto|mobile");
  });

  it("gives a touch tablet or foldable with a wide viewport the desktop layout", () => {
    mockViewport({ narrow: false, touch: true, screen: 820 });
    renderProbe();
    expect(probe()).toBe("desktop|auto|desktop");
  });

  it("still gives a narrow window on a tablet (split view) the mobile layout", () => {
    mockViewport({ narrow: true, touch: true, screen: 820 });
    renderProbe();
    expect(probe()).toBe("mobile|auto|mobile");
  });

  it("follows resizes and rotation without a reload, and stops listening on unmount", () => {
    const viewport = mockViewport({ narrow: false });
    const { unmount } = renderProbe();
    expect(probe()).toBe("desktop|auto|desktop");
    act(() => viewport.set({ narrow: true }));
    expect(probe()).toBe("mobile|auto|mobile");
    act(() => viewport.set({ narrow: false }));
    expect(probe()).toBe("desktop|auto|desktop");
    unmount();
    expect(viewport.listeners.size).toBe(0);
  });

  it("falls back to desktop when matchMedia is missing", () => {
    const original = window.matchMedia;
    // @ts-expect-error simulating an old browser
    window.matchMedia = undefined;
    expect(detectMode()).toBe("desktop");
    window.matchMedia = original;
  });
});

describe("override precedence", () => {
  it("a saved mobile setting beats a wide screen", () => {
    mockViewport({ narrow: false });
    writeUiModeSetting("mobile");
    renderProbe();
    expect(probe()).toBe("mobile|mobile|desktop");
  });

  it("a saved desktop setting beats a narrow touch screen", () => {
    mockViewport({ narrow: true, touch: true });
    writeUiModeSetting("desktop");
    renderProbe();
    expect(probe()).toBe("desktop|desktop|mobile");
  });

  it("a forced mode ignores resizes", () => {
    const viewport = mockViewport({ narrow: false });
    writeUiModeSetting("desktop");
    renderProbe();
    act(() => viewport.set({ narrow: true }));
    expect(probe()).toBe("desktop|desktop|mobile");
  });

  it("changing the setting updates the layout and the cookie", async () => {
    mockViewport({ narrow: true });
    renderProbe();
    await userEvent.click(screen.getByText("desktop"));
    expect(probe()).toBe("desktop|desktop|mobile");
    expect(readUiModeSetting()).toBe("desktop");
  });

  it("a corrupt cookie is treated as auto", () => {
    mockViewport({ narrow: true });
    document.cookie = "lumtracker_ui=%7Bbroken; Path=/";
    renderProbe();
    expect(probe()).toBe("mobile|auto|mobile");
  });
});

describe("server preference", () => {
  const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

  it("the server value wins after load and re-syncs the cookie", async () => {
    mockViewport({ narrow: false });
    writeUiModeSetting("mobile");
    mockApi({
      ...auth,
      "GET /api/me/preferences": { status: 200, body: { title_language: "english", ui_mode: "desktop" } },
      "GET /api/home": { status: 200, body: { entry_count: 0 } },
    });
    renderApp("/watch/home");
    // First paint uses the cookie ...
    expect(document.documentElement.dataset.uiMode).toBe("mobile");
    // ... and the server value replaces it.
    await waitFor(() => expect(document.documentElement.dataset.uiMode).toBe("desktop"));
    expect(readUiModeSetting()).toBe("desktop");
  });

  it("setting it from Settings saves with PATCH and rolls back on failure", async () => {
    mockViewport({ narrow: false });
    let fail = true;
    let saved = "auto";
    const api = mockApi({
      ...auth,
      "GET /api/me/preferences": () => ({ status: 200, body: { title_language: "english", ui_mode: saved } }),
      "GET /api/sources": { status: 200, body: [] },
      "PATCH /api/me/preferences": () => {
        if (fail) return { status: 500, body: { error: { code: "x", message: "database is locked" } } };
        saved = "mobile";
        return { status: 200, body: { title_language: "english", ui_mode: "mobile" } };
      },
    });
    renderApp("/settings/general");
    const select = await screen.findByRole("combobox", { name: "Layout" });
    expect(select).toHaveValue("auto");
    expect(screen.getAllByRole("option").filter((o) => ["Auto", "Mobile", "Desktop"].includes(o.textContent!))).toHaveLength(3);
    await userEvent.selectOptions(select, "mobile");
    expect(await screen.findByText(/database is locked/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("auto"));
    expect(readUiModeSetting()).toBe("auto");
    fail = false;
    // The failed save refetches the preferences; let that settle before the next try.
    await waitFor(() =>
      expect(api.calls.filter((c) => c.key === "GET /api/me/preferences").length).toBeGreaterThan(1),
    );
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Layout" }), "mobile");
    await waitFor(() => expect(document.documentElement.dataset.uiMode).toBe("mobile"));
    expect(readUiModeSetting()).toBe("mobile");
    expect(api.calls.filter((c) => c.key === "PATCH /api/me/preferences").at(-1)?.body).toEqual({ ui_mode: "mobile" });
  });
});

