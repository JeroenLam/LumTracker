import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { EntryItem } from "./EntryItem";
import { entryMeta } from "./meta";
import { MIN_SEGMENT_SHARE, segmentShares } from "./seasons";
import { EntryProgress, SegmentedProgress } from "./SegmentedProgress";
import type { Entry, SeasonSummary } from "./api";
import { GroupSection } from "@/features/groups/GroupSection";
import { MemberControls } from "@/features/groups/MemberControls";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const season = (
  n: number,
  unit_count: number,
  completed_count: number,
): SeasonSummary => ({
  season_number: n,
  unit_count,
  completed_count,
  state:
    completed_count >= unit_count
      ? "completed"
      : completed_count > 0
        ? "watching"
        : "not_started",
  score: null,
  year: null,
});

function entry(
  over: Record<string, unknown> = {},
  media: Record<string, unknown> = {},
): Entry {
  return {
    id: 1,
    status: "current",
    progress: 20,
    progress_volumes: null,
    score: null,
    notes: null,
    repeat_count: 0,
    started_on: null,
    completed_on: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    media: {
      id: 11,
      title: "Frieren",
      media_type: "series",
      cover_url: null,
      genres: [],
      format: "tv",
      release_status: "finished",
      unit_count: 40,
      volume_count: null,
      year: 2023,
      ...media,
    },
    seasons: [
      season(2, 12, 5),
      season(1, 24, 24),
      season(3, 2, 0),
      season(0, 2, 1),
    ],
    ...over,
  } as unknown as Entry;
}

describe("segmentShares", () => {
  it("is proportional to episode counts with a minimum share", () => {
    const shares = segmentShares([
      { unit_count: 50 },
      { unit_count: 49 },
      { unit_count: 1 },
    ]);
    expect(shares[0]! / shares[1]!).toBeCloseTo(50 / 49);
    expect(shares[2]).toBe(MIN_SEGMENT_SHARE);
  });

  it("falls back to equal shares when no season has episodes", () => {
    expect(segmentShares([{ unit_count: 0 }, { unit_count: 0 }])).toEqual([
      0.5, 0.5,
    ]);
  });
});

describe("SegmentedProgress", () => {
  it("renders one labelled segment per season, specials last and dimmed", () => {
    render(<SegmentedProgress entry={entry()} />);
    const segments = screen.getAllByTestId("season-segment");
    expect(segments.map((s) => s.title)).toEqual([
      "Season 1: 24 of 24",
      "Season 2: 5 of 12",
      "Season 3: 0 of 2",
      "Specials: 1 of 2",
    ]);
    expect(segments[3]).toHaveClass("opacity-60");
    const bar = screen.getByRole("progressbar", { name: "Season 2: 5 of 12" });
    expect(bar).toHaveAttribute("aria-valuenow", "5");
    expect(bar).toHaveAttribute("aria-valuemax", "12");
    expect(
      screen.getByRole("group", { name: "Progress by season for Frieren" }),
    ).toBeInTheDocument();
  });

  it("sizes segments by episode count with a minimum width", () => {
    render(<SegmentedProgress entry={entry()} />);
    const grow = screen
      .getAllByTestId("season-segment")
      .map((s) => Number.parseFloat(s.style.flexGrow));
    expect(grow[0]! / grow[1]!).toBeCloseTo(2);
    expect(grow[2]).toBeCloseTo(MIN_SEGMENT_SHARE);
  });

  it("shows a compact legend that can be turned off", () => {
    const { rerender } = render(<SegmentedProgress entry={entry()} />);
    expect(screen.getByTestId("season-legend")).toHaveTextContent(
      "S1 24/24 · S2 5/12 · S3 0/2 · SP 1/2",
    );
    rerender(<SegmentedProgress entry={entry()} legend={false} />);
    expect(screen.queryByTestId("season-legend")).not.toBeInTheDocument();
  });
});

describe("EntryProgress", () => {
  it("keeps the single bar without seasons or with one season", () => {
    const { rerender } = render(
      <EntryProgress entry={entry({ seasons: [] })} />,
    );
    expect(screen.getAllByRole("progressbar")).toHaveLength(1);
    expect(screen.getByRole("progressbar")).toHaveAccessibleName(
      "Progress for Frieren",
    );
    rerender(<EntryProgress entry={entry({ seasons: [season(1, 12, 3)] })} />);
    expect(screen.getAllByRole("progressbar")).toHaveLength(1);
    rerender(<EntryProgress entry={entry()} />);
    expect(screen.getAllByRole("progressbar")).toHaveLength(4);
  });
});

describe("release year", () => {
  it("formats year and format, tolerating unknowns", () => {
    expect(entryMeta(entry())).toBe("2023 · TV");
    expect(
      entryMeta(entry({}, { year: null, format: null, media_type: "movie" })),
    ).toBe("Movies");
    expect(entryMeta(entry({}, { year: 1999, format: "one_shot" }))).toBe(
      "1999 · ONE SHOT",
    );
  });

  it.each(["grid", "list"] as const)("shows the year on %s cards", (view) => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <EntryItem entry={entry()} view={view} onUpdate={() => {}} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByTestId("entry-meta")).toHaveTextContent("2023 · TV");
    expect(screen.getAllByTestId("season-segment")).toHaveLength(4);
  });

  it("shows the year and per-season bars on group members", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <MemberControls
            groupId={1}
            entry={entry()}
            readOnly={false}
            onUpdate={() => {}}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(
      within(screen.getByTestId("member-meta")).getByText(/2023 · TV/),
    ).toBeInTheDocument();
    expect(screen.getAllByTestId("season-segment")).toHaveLength(4);
  });

  it("shows the earliest member year in the group section", () => {
    const group = {
      id: 3,
      name: "Frieren saga",
      cover_url: null,
      member_count: 2,
      completed_members: 0,
      completed_units: 0,
      total_units: 10,
      unknown_total_members: 0,
      members: [
        { label: null, entry: entry({}, { year: 2026 }) },
        { label: null, entry: entry({ id: 2 }, { year: 2023 }) },
      ],
    } as unknown as Parameters<typeof GroupSection>[0]["group"];
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <GroupSection group={group} view="grid" onUpdate={() => {}} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByText(/2023 · 2 entries/)).toBeInTheDocument();
  });
});
