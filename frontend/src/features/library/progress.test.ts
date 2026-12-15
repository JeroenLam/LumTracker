import type { Entry } from "./api";
import { atMax, formatProgress, progressValue, unitsTotal } from "./progress";

const entry = (
  progress: number,
  media: Record<string, unknown>,
  status = "current",
): Entry =>
  ({
    progress,
    status,
    media: { media_type: "anime", ...media },
  }) as unknown as Entry;

describe("progress totals", () => {
  it("measures against the units out, not the announced count", () => {
    const e = entry(16, { unit_count: 24, units_out: 17 });
    expect(unitsTotal(e.media)).toBe(17);
    expect(formatProgress(e)).toBe("16 / 17 episodes");
    expect(progressValue(e)).toEqual({ now: 16, max: 17 });
    expect(atMax(e)).toBe(false);
    expect(atMax(entry(17, { unit_count: 24, units_out: 17 }))).toBe(true);
  });

  it("falls back to the announced count when units_out is absent or unknown", () => {
    expect(unitsTotal({ unit_count: 12 })).toBe(12);
    expect(unitsTotal({ unit_count: 12, units_out: null })).toBe(12);
    expect(unitsTotal({ unit_count: null, units_out: null })).toBeNull();
    expect(progressValue(entry(3, { unit_count: 12 }))).toEqual({
      now: 3,
      max: 12,
    });
  });

  it("keeps an indeterminate bar when nothing is known", () => {
    expect(progressValue(entry(3, {}))).toEqual({ now: 3, max: null });
  });
});

describe("book progress", () => {
  it("is a page counter against the page count", () => {
    const e = entry(212, { media_type: "book", unit_count: 480, units_out: 480 });
    expect(formatProgress(e)).toBe("212 / 480 pages");
    expect(progressValue(e)).toEqual({ now: 212, max: 480 });
    expect(atMax(e)).toBe(false);
    expect(atMax(entry(480, { media_type: "book", unit_count: 480, units_out: 480 }))).toBe(true);
    expect(formatProgress(entry(50, { media_type: "book" }))).toBe("50 pages");
  });
});
