import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { mockApi } from "@/test/utils";
import { StatsView } from "./StatsView";
import { formatMinutes, humanize, periodLabel } from "./format";

const months = Array.from({ length: 12 }, (_, i) => ({
  period: `2024-${String(i + 1).padStart(2, "0")}`,
  units: i === 0 ? 5 : 0,
  minutes: 0,
}));

const cat = (media_type: string, entries: number, units = 0, minutes = 0) => ({
  media_type,
  entries,
  units,
  minutes,
  mean_score: entries ? 70 : null,
});

const stats = (over = {}) => ({
  year: null,
  media_type: null,
  categories: [
    cat("anime", 2, 12, 200),
    cat("manga", 1, 40),
    cat("movie", 0),
    cat("series", 0),
  ],
  available_years: [2024, 2023],
  totals: {
    entries: 3,
    episodes_watched: 12,
    chapters_read: 40,
    pages_read: 0,
    minutes_watched: 200,
    mean_score: 80.5,
  },
  activity: [
    { period: "2023", units: 41, minutes: 10 },
    { period: "2024", units: 3, minutes: 5 },
  ],
  statuses: [
    { key: "completed", count: 2 },
    { key: "planning", count: 0 },
  ],
  media_types: [{ key: "anime", count: 3 }],
  genres: [{ key: "Action", count: 2 }],
  scores: Array.from({ length: 10 }, (_, i) => ({
    key: String(i + 1),
    count: i === 8 ? 2 : 0,
  })),
  studios: [],
  authors: [{ key: "Author B", count: 1 }],
  recap: null,
  ...over,
});

function renderView(path = "/watch/stats") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <StatsView />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("format helpers", () => {
  it("formats durations, periods and keys", () => {
    expect(formatMinutes(0)).toBe("0m");
    expect(formatMinutes(45)).toBe("45m");
    expect(formatMinutes(60)).toBe("1h");
    expect(formatMinutes(200)).toBe("3h 20m");
    expect(formatMinutes(1440)).toBe("1d");
    expect(formatMinutes(1441)).toBe("1d 1m");
    expect(formatMinutes(3 * 1440 + 4 * 60 + 12)).toBe("3d 4h 12m");
    expect(formatMinutes(10 * 1440 + 60)).toBe("10d 1h");
    expect(periodLabel("2024-03")).toBe("Mar 2024");
    expect(periodLabel("2024")).toBe("2024");
    expect(humanize("not_yet")).toBe("Not yet");
  });
});

describe("StatsView", () => {
  it("shows tiles and charts, each with a text alternative table", async () => {
    mockApi({ "GET /api/stats": { status: 200, body: stats() } });
    renderView();
    expect((await screen.findAllByText("3h 20m")).length).toBeGreaterThan(0);
    expect(screen.getByText("80.5/100")).toBeInTheDocument();
    const charts = screen.getAllByRole("img");
    expect(charts.length).toBeGreaterThanOrEqual(5);
    expect(
      screen.getByRole("img", { name: /Top genres.*Action: 2/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /per year.*2023: 41/ }),
    ).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Top genres" });
    expect(
      within(table).getByRole("row", { name: /Action 2/ }),
    ).toBeInTheDocument();
    // empty charts say so instead of rendering nothing
    expect(screen.getByText("No data for this period.")).toBeInTheDocument();
  });

  it("requests the year chosen in the picker and shows the recap", async () => {
    const { calls } = mockApi({
      "GET /api/stats": (req) =>
        new URL(req.url).searchParams.get("year")
          ? {
              status: 200,
              body: stats({
                year: 2024,
                activity: months,
                recap: {
                  completed_titles: 1,
                  top_genre: "Action",
                  highest_rated: { media_id: 1, title: "Anime One", score: 85 },
                  busiest_month: "2024-01",
                },
              }),
            }
          : { status: 200, body: stats() },
    });
    renderView();
    await userEvent.selectOptions(
      await screen.findByLabelText("Period"),
      "2024",
    );
    expect(
      await screen.findByRole("heading", { name: "2024 recap" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Your highest rated title was Anime One (85/100)."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Your busiest month was Jan 2024."),
    ).toBeInTheDocument();
    expect(calls.at(-1)?.key).toBe("GET /api/stats");
  });

  it("shows the per-category breakdown and only tabs for types with entries", async () => {
    mockApi({ "GET /api/stats": { status: 200, body: stats() } });
    renderView();
    expect(
      await screen.findByRole("heading", { name: "By category" }),
    ).toBeInTheDocument();
    const group = screen.getByRole("group", { name: "Media type" });
    // Manga belongs to Read: the Watch stats offer neither a tab nor a row for it.
    expect(
      within(group)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["All", "Anime"]);
    expect(screen.queryByRole("row", { name: /Manga/ })).not.toBeInTheDocument();
    expect(
      screen.getByRole("row", { name: /Anime 2 12 episodes 3h 20m/ }),
    ).toBeInTheDocument();
  });

  it("filters by type from the URL and hides irrelevant figures", async () => {
    const urls: URL[] = [];
    mockApi({
      "GET /api/stats": (req) => {
        urls.push(new URL(req.url));
        return {
          status: 200,
          body: stats({
            media_type: new URL(req.url).searchParams.get("type"),
            totals: {
              entries: 1,
              episodes_watched: 0,
              chapters_read: 40,
              pages_read: 0,
              minutes_watched: 0,
              mean_score: 100,
            },
          }),
        };
      },
    });
    renderView("/read/stats?type=manga&year=2024");
    expect(await screen.findByText("Chapters read")).toBeInTheDocument();
    expect(screen.queryByText("Time watched")).not.toBeInTheDocument();
    expect(
      screen.queryByText("Episodes and films watched"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "By category" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Manga", pressed: true }),
    ).toBeInTheDocument();
    const url = urls.at(-1)!;
    expect(url.searchParams.get("type")).toBe("manga");
    expect(url.searchParams.get("year")).toBe("2024");
    expect(url.searchParams.get("module")).toBe("read");
    await userEvent.click(screen.getByRole("button", { name: "All" }));
    expect((await screen.findAllByText("Time watched")).length).toBeGreaterThan(0);
  });

  it("shows an empty state for an empty library", async () => {
    mockApi({
      "GET /api/stats": {
        status: 200,
        body: stats({
          totals: {
            entries: 0,
            episodes_watched: 0,
            chapters_read: 0,
            pages_read: 0,
            minutes_watched: 0,
            mean_score: null,
          },
          available_years: [],
        }),
      },
    });
    renderView();
    expect(await screen.findByText(/No stats yet/)).toBeInTheDocument();
    expect(screen.queryAllByRole("img")).toHaveLength(0);
  });

  it("shows an empty state for a year without activity", async () => {
    mockApi({
      "GET /api/stats": {
        status: 200,
        body: stats({
          year: 2020,
          totals: {
            entries: 0,
            episodes_watched: 0,
            chapters_read: 0,
            pages_read: 0,
            minutes_watched: 0,
            mean_score: null,
          },
        }),
      },
    });
    renderView("/watch/stats?year=2020");
    expect(
      await screen.findByText("Nothing tracked in 2020 yet."),
    ).toBeInTheDocument();
  });

  it("reports errors", async () => {
    mockApi({ "GET /api/stats": { status: 500, body: { detail: "boom" } } });
    renderView();
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});
