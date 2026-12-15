import { STATUSES } from "./statuses";
import { statusTint } from "./statusTint";

describe("statusTint", () => {
  it("keeps current as the plain card and the unknown too", () => {
    expect(statusTint("current")).toContain("bg-white");
    expect(statusTint("current")).toContain("dark:bg-slate-900");
    expect(statusTint("whatever")).toBe(statusTint("current"));
    expect(statusTint("repeating")).toBe(statusTint("current"));
  });

  it("tints completed green, paused and dropped red, dropped darker", () => {
    expect(statusTint("completed")).toContain("emerald");
    expect(statusTint("paused")).toContain("rose-500/10");
    expect(statusTint("dropped")).toContain("rose-500/20");
    expect(statusTint("paused")).not.toBe(statusTint("dropped"));
  });

  it("makes planning lighter than the plain card", () => {
    expect(statusTint("planning")).toContain("bg-white/50");
    expect(statusTint("planning")).not.toBe(statusTint("current"));
  });

  it("gives every status a light and a dark variant, all distinct except plain ones", () => {
    const seen = new Set<string>();
    for (const s of STATUSES) {
      const classes = statusTint(s.id);
      expect(classes).toMatch(/\bborder-/);
      expect(classes).toMatch(/\bbg-/);
      expect(classes).toMatch(/dark:border-/);
      expect(classes).toMatch(/dark:bg-/);
      seen.add(classes);
    }
    expect(seen.size).toBe(5); // current and repeating share the plain card
  });
});
