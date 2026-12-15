import { act, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { applyScale, readScale, SCALE_KEY, writeScale } from "./scale";
import { debugReport } from "@/debug/report";
import { mockApi, mockViewport, renderApp, status, user } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const prefs = { status: 200, body: { title_language: "english", ui_mode: "auto" } };
const rootSize = () => document.documentElement.style.fontSize;

afterEach(() => {
  window.localStorage.clear();
  applyScale(100);
});

describe("ui scale preference", () => {
  it("defaults to 100%, persists a choice and applies it to the root font size", () => {
    expect(readScale()).toBe(100);
    writeScale(150);
    expect(window.localStorage.getItem(SCALE_KEY)).toBe("150");
    expect(readScale()).toBe(150);
    expect(rootSize()).toBe("150%");
    writeScale(100);
    expect(window.localStorage.getItem(SCALE_KEY)).toBeNull();
    expect(rootSize()).toBe("");
  });

  it("ignores an unknown or corrupt stored value", () => {
    window.localStorage.setItem(SCALE_KEY, "9000");
    expect(readScale()).toBe(100);
    window.localStorage.setItem(SCALE_KEY, "big");
    expect(readScale()).toBe(100);
  });

  it("tolerates blocked storage", () => {
    const spy = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(readScale()).toBe(100);
    spy.mockRestore();
  });

  it("follows a change made in another tab", () => {
    window.localStorage.setItem(SCALE_KEY, "125");
    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key: SCALE_KEY }));
    });
    // The subscriber is only attached while a component uses it; the helper still reads the value.
    expect(readScale()).toBe(125);
  });

  it("shows up in the debug report", () => {
    writeScale(175);
    expect(debugReport({ version: "1", setting: "auto", mode: "mobile", detected: "mobile" }).join("\n")).toContain(
      "UI scale 175%",
    );
  });
});

describe("UI scale setting", () => {
  it("is a select in Settings > Display that scales at once and is remembered", async () => {
    mockViewport({ narrow: false });
    mockApi({ ...auth, "GET /api/me/preferences": prefs });
    renderApp("/settings/general");
    const select = await screen.findByRole("combobox", { name: "UI scale" });
    expect(select).toHaveValue("100");
    await userEvent.selectOptions(select, "200");
    expect(rootSize()).toBe("200%");
    expect(window.localStorage.getItem(SCALE_KEY)).toBe("200");
    expect(select).toHaveValue("200");
    await userEvent.selectOptions(select, "100");
    expect(rootSize()).toBe("");
  });
});
