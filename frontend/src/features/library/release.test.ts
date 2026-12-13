import type { Entry } from "./api";
import {
  behindCount,
  formatAge,
  formatExactRelease,
  formatRelativeRelease,
  hasReleaseBadges,
  isCaughtUp,
  latestChapter,
  nextBadge,
  showsLatestChapter,
  unitLabel,
} from "./release";

// Local-time constructors keep these independent of the machine's time zone.
const NOW = new Date(2026, 5, 3, 12, 0); // Wed 3 Jun 2026, 12:00 local
const at = (days: number, hours = 0, minutes = 0) =>
  new Date(NOW.getTime() + ((days * 24 + hours) * 60 + minutes) * 60_000);
const rel = (d: Date) => formatRelativeRelease(d, NOW, "en-US");

describe("formatRelativeRelease", () => {
  it("counts minutes and hours within a day", () => {
    expect(rel(at(0, 0, 25))).toBe("in 25m");
    expect(rel(at(0, 0, 0.5))).toBe("in 1m");
    expect(rel(at(0, 3, 40))).toBe("in 3h");
    expect(rel(at(0, 23, 59))).toBe("in 23h");
  });

  it("says tomorrow for the next calendar day beyond 24 hours", () => {
    expect(rel(new Date(2026, 5, 4, 20, 0))).toBe("tomorrow");
    expect(rel(new Date(2026, 5, 4, 12, 30))).toBe("tomorrow");
  });

  it("stays relative in hours when the next calendar day is under a day away", () => {
    expect(rel(new Date(2026, 5, 4, 1, 0))).toBe("in 13h");
  });

  it("uses days and hours for the day after tomorrow", () => {
    expect(rel(new Date(2026, 5, 5, 16, 0))).toBe("in 2d 4h");
    expect(rel(new Date(2026, 5, 5, 12, 0))).toBe("in 2d");
  });

  it("uses weekday and time within a week", () => {
    expect(rel(new Date(2026, 5, 5, 20, 0))).toBe("in 2d 8h");
    expect(rel(new Date(2026, 5, 6, 20, 0))).toBe("Sat 20:00");
  });

  it("uses a date beyond a week, with the year only when it differs", () => {
    expect(rel(new Date(2026, 5, 20, 9, 0))).toBe("Jun 20");
    expect(rel(new Date(2027, 0, 14, 9, 0))).toBe("Jan 14, 2027");
  });

  it("says now for a time that already passed", () => {
    expect(rel(at(0, -1))).toBe("now");
  });
});

describe("unitLabel", () => {
  it("formats per media type", () => {
    expect(unitLabel({ season_number: 2, unit_number: 5 }, "series")).toBe(
      "S02E05",
    );
    expect(unitLabel({ season_number: 0, unit_number: 5 }, "anime")).toBe(
      "Ep. 5",
    );
    expect(unitLabel({ season_number: 0, unit_number: 112 }, "manga")).toBe(
      "Ch. 112",
    );
    expect(unitLabel({ season_number: 0, unit_number: 1 }, "movie")).toBe("");
  });
});

function entry(
  over: Partial<Entry> = {},
  media: Partial<Entry["media"]> = {},
): Entry {
  return {
    id: 1,
    status: "current",
    progress: 3,
    behind: 0,
    media: {
      id: 10,
      title: "T",
      media_type: "series",
      airing: true,
      next_release: {
        released_at: at(2, 4).toISOString(),
        unit_number: 5,
        season_number: 2,
      },
      ...media,
    },
    ...over,
  } as Entry;
}

describe("nextBadge", () => {
  it("carries the unit, relative time and exact date", () => {
    const b = nextBadge(entry(), NOW, "en-US")!;
    expect(b.text).toBe("Next: S02E05 in 2d 4h");
    expect(b.detail).toContain("S02E05");
    expect(b.detail).toBe(
      `Next release: S02E05, ${formatExactRelease(at(2, 4), "en-US")}`,
    );
  });

  it("is hidden for completed and dropped entries and without a date", () => {
    expect(nextBadge(entry({ status: "completed" }), NOW)).toBeNull();
    expect(nextBadge(entry({ status: "dropped" }), NOW)).toBeNull();
    expect(nextBadge(entry({}, { next_release: null }), NOW)).toBeNull();
  });

  it("omits the unit for a film", () => {
    const b = nextBadge(entry({}, { media_type: "movie" }), NOW, "en-US")!;
    expect(b.text).toBe("Next: in 2d 4h");
  });
});

describe("behind and caught up", () => {
  it("counts behind for followed statuses only", () => {
    expect(behindCount({ behind: 3, status: "current" })).toBe(3);
    expect(behindCount({ behind: 3, status: "completed" })).toBe(3);
    expect(behindCount({ behind: 3, status: "planning" })).toBe(0);
    expect(behindCount({ behind: 3, status: "dropped" })).toBe(0);
    expect(behindCount({ behind: null, status: "current" })).toBe(0);
  });

  it("is caught up only when airing, at zero and being followed", () => {
    expect(isCaughtUp(entry())).toBe(true);
    expect(isCaughtUp(entry({ behind: 2 }))).toBe(false);
    expect(isCaughtUp(entry({ behind: null }))).toBe(false);
    expect(isCaughtUp(entry({}, { airing: false }))).toBe(false);
    expect(isCaughtUp(entry({ status: "paused" }))).toBe(false);
  });

  it("reserves the badge line only for entries that can show one", () => {
    expect(hasReleaseBadges(entry())).toBe(true);
    expect(
      hasReleaseBadges(
        entry({ behind: 0 }, { airing: false, next_release: null }),
      ),
    ).toBe(false);
  });
});

describe("formatAge", () => {
  it("says how long ago in the largest sensible unit", () => {
    const ago = (days: number, hours = 0) => formatAge(at(-days, -hours), NOW);
    expect(ago(0, 0)).toBe("just now");
    expect(ago(0, 1)).toBe("1 hour ago");
    expect(ago(0, 5)).toBe("5 hours ago");
    expect(ago(1)).toBe("1 day ago");
    expect(ago(2)).toBe("2 days ago");
    expect(ago(45)).toBe("45 days ago");
    expect(ago(90)).toBe("3 months ago");
    expect(ago(400)).toBe("13 months ago");
    expect(ago(800)).toBe("2 years ago");
  });

  it("accepts ISO strings and tolerates missing or broken dates", () => {
    expect(formatAge(at(-3).toISOString(), NOW)).toBe("3 days ago");
    expect(formatAge(at(1), NOW)).toBe("just now");
    expect(formatAge(null, NOW)).toBe("");
    expect(formatAge(undefined, NOW)).toBe("");
    expect(formatAge("not a date", NOW)).toBe("");
  });
});

describe("latestChapter", () => {
  it("names the number, the source and its age", () => {
    const info = latestChapter(
      {
        latest_chapter: 1123,
        latest_chapter_source: "mangaupdates",
        latest_chapter_at: at(-2).toISOString(),
      },
      NOW,
    )!;
    expect(info.text).toBe("ch. 1123");
    expect(info.detail).toBe("ch. 1123 (MangaUpdates, 2 days ago)");
  });

  it("keeps decimals, maps MangaDex and degrades without a date or source", () => {
    expect(
      latestChapter(
        {
          latest_chapter: 12.5,
          latest_chapter_source: "mangadex",
          latest_chapter_at: null,
        },
        NOW,
      )!.detail,
    ).toBe("ch. 12.5 (MangaDex)");
    expect(latestChapter({ latest_chapter: 7 }, NOW)!.detail).toBe("ch. 7");
    expect(
      latestChapter({ latest_chapter: 7, latest_chapter_source: "other" }, NOW)!
        .source,
    ).toBe("other");
  });

  it("is null when nothing usable is known", () => {
    expect(latestChapter({}, NOW)).toBeNull();
    expect(latestChapter({ latest_chapter: null }, NOW)).toBeNull();
    expect(latestChapter({ latest_chapter: 0 }, NOW)).toBeNull();
    expect(latestChapter({ latest_chapter: Number.NaN }, NOW)).toBeNull();
  });

  it("shows on manga entries that are not dropped and reserves the badge line", () => {
    const manga: Partial<Entry["media"]> = {
      media_type: "manga",
      airing: false,
      next_release: null,
      latest_chapter: 50,
      latest_chapter_source: "mangaupdates",
    };
    expect(showsLatestChapter(entry({ behind: 0 }, manga))).toBe(true);
    expect(hasReleaseBadges(entry({ behind: 0 }, manga))).toBe(true);
    expect(showsLatestChapter(entry({ status: "dropped" }, manga))).toBe(false);
    expect(
      showsLatestChapter(entry({}, { ...manga, media_type: "anime" })),
    ).toBe(false);
    expect(
      showsLatestChapter(entry({}, { ...manga, latest_chapter: null })),
    ).toBe(false);
  });
});
