import { LIBRARY_COOKIE, clearPrefs, readPrefs, writePrefs } from "./prefs";

const setCookie = (value: unknown) => {
  document.cookie = `${LIBRARY_COOKIE}=${encodeURIComponent(JSON.stringify(value))}; Path=/`;
};

describe("library cookie per module", () => {
  beforeEach(() => clearPrefs());

  it("still reads a cookie written before modules existed as Watch's settings", () => {
    setCookie({ view: "list", group: "franchise", sort: "title", dir: "asc", hideCompleted: true, pageSize: 48 });
    expect(readPrefs()).toEqual({
      view: "list",
      group: "franchise",
      sort: "title",
      dir: "asc",
      hideCompleted: true,
      pageSize: 48,
    });
    expect(readPrefs("watch")).toEqual(readPrefs());
    // Read starts from the defaults rather than inheriting Watch's choices.
    expect(readPrefs("read")).toMatchObject({ view: "grid", group: "custom", sort: "updated", pageSize: 24 });
  });

  it("keeps each module's choices apart in one cookie", () => {
    writePrefs({ sort: "title", view: "list" });
    writePrefs({ sort: "score", pageSize: 100 }, "read");
    expect(readPrefs()).toMatchObject({ sort: "title", view: "list", pageSize: 24 });
    expect(readPrefs("read")).toMatchObject({ sort: "score", view: "grid", pageSize: 100 });
    // Watch's settings stay at the top level, so an older build reading the cookie still works.
    const raw = JSON.parse(decodeURIComponent(document.cookie.split("=")[1] ?? "")) as Record<string, unknown>;
    expect(raw).toMatchObject({ sort: "title", view: "list", read: { sort: "score", pageSize: 100 } });
    // Writing Watch again does not drop Read's.
    writePrefs({ hideCompleted: true });
    expect(readPrefs("read").sort).toBe("score");
  });

  it("ignores a corrupt module entry", () => {
    setCookie({ sort: "title", read: "nope" });
    expect(readPrefs("read").sort).toBe("updated");
    expect(readPrefs().sort).toBe("title");
  });
});
