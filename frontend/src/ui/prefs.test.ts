import { clearUiModeSetting, readUiModeSetting, UI_COOKIE, writeUiModeSetting } from "./prefs";

describe("ui mode cookie", () => {
  it("defaults to auto when there is no cookie", () => {
    expect(readUiModeSetting()).toBe("auto");
  });

  it("round-trips each setting", () => {
    for (const mode of ["mobile", "desktop", "auto"] as const) {
      writeUiModeSetting(mode);
      expect(readUiModeSetting()).toBe(mode);
    }
  });

  it("stores JSON in lumtracker_ui", () => {
    writeUiModeSetting("mobile");
    expect(UI_COOKIE).toBe("lumtracker_ui");
    expect(document.cookie).toContain(`lumtracker_ui=${encodeURIComponent('{"mode":"mobile"}')}`);
  });

  it("sets a year-long SameSite=Lax cookie, Secure only over https", () => {
    const set = vi.spyOn(document, "cookie", "set");
    writeUiModeSetting("desktop");
    const written = set.mock.calls[0]![0];
    expect(written).toContain("Max-Age=31536000");
    expect(written).toContain("SameSite=Lax");
    expect(written).toContain("Path=/");
    expect(written).not.toContain("Secure");
    vi.stubGlobal("location", { protocol: "https:" });
    writeUiModeSetting("desktop");
    expect(set.mock.calls[1]![0]).toContain("; Secure");
    vi.unstubAllGlobals();
  });

  it.each(["not-json", "%7B%22mode%22%3A%22tablet%22%7D", "null", "%E0%A4%A", encodeURIComponent('"mobile"')])(
    "reads a corrupt cookie (%s) as auto",
    (raw) => {
      document.cookie = `${UI_COOKIE}=${raw}; Path=/`;
      expect(readUiModeSetting()).toBe("auto");
    },
  );

  it("clears the cookie", () => {
    writeUiModeSetting("mobile");
    clearUiModeSetting();
    expect(readUiModeSetting()).toBe("auto");
  });
});
