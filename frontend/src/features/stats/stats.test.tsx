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
    books_finished: 0,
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
  books: emptyBooks,
  recap: null,
  ...over,
});

const emptyBooks = {
  activity: [],
  rating_distribution: Array.from({ length: 10 }, (_, i) => ({
    key: String(i + 1),
    count: 0,
  })),
  mean_rating: null,
  longest: null,
  shortest: null,
  average_pages: null,
  top_authors: [],
  top_genres: [],
  reading_count: 0,
  currently_reading: [],
};

/** A year of book figures: two books finished in February and two in June. */
const bookStats = (over = {}) =>
  stats({
    year: 2024,
    media_type: "book",
    categories: [cat("book", 4, 1344, 0)],
    totals: {
      entries: 4,
      episodes_watched: 0,
      chapters_read: 0,
      pages_read: 1344,
      minutes_watched: 0,
      mean_score: 70,
      books_finished: 4,
    },
    activity: [],
    statuses: [
      { key: "completed", count: 4 },
      { key: "current", count: 1 },
    ],
    media_types: [],
    genres: [],
    studios: [],
    authors: [],
    books: {
      activity: months.map((m, i) => ({
        period: m.period,
        finished: i === 1 || i === 5 ? 2 : 0,
        pages: i === 1 ? 774 : i === 5 ? 570 : 0,
      })),
      rating_distribution: Array.from({ length: 10 }, (_, i) => ({
        key: String(i + 1),
        count: i >= 4 && i <= 8 ? 1 : 0,
      })),
      mean_rating: 70,
      longest: { media_id: 5, title: "Tie A", pages: 474 },
      shortest: { media_id: 3, title: "Persuasion", pages: 250 },
      average_pages: 360,
      top_authors: [
        { key: "Herbert", count: 2 },
        { key: "Anon Writer", count: 1 },
      ],
      top_genres: [{ key: "Sci-Fi", count: 3 }],
      reading_count: 1,
      currently_reading: [
        { media_id: 8, title: "Reading now", progress: 120, pages: 500, pages_left: 380 },
      ],
    },
    recap: {
      completed_titles: 4,
      top_genre: null,
      highest_rated: null,
      busiest_month: "2024-02",
      books: {
        finished: 4,
        top_genre: "Sci-Fi",
        highest_rated: { media_id: 4, title: "Rocket", score: 80 },
        busiest_month: "2024-02",
      },
    },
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
                  books: {
                    finished: 0,
                    top_genre: null,
                    highest_rated: null,
                    busiest_month: null,
                  },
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

  it("shows the book tiles and breakdown on All", async () => {
    mockApi({
      "GET /api/stats": {
        status: 200,
        body: stats({
          categories: [cat("anime", 2, 12, 200), cat("manga", 1, 40), cat("book", 4, 1344, 0)],
          totals: {
            entries: 7,
            episodes_watched: 12,
            chapters_read: 40,
            pages_read: 1344,
            minutes_watched: 200,
            mean_score: 80.5,
            books_finished: 4,
          },
        }),
      },
    });
    renderView("/read/stats");
    expect(await screen.findByText("Books finished")).toBeInTheDocument();
    expect(screen.getByText("Pages read")).toBeInTheDocument();
    // All still shows the watch figures next to the book ones
    expect(screen.getAllByText("Time watched").length).toBeGreaterThan(0);
    const row = await screen.findByRole("row", { name: /Books 4 1344 pages/ });
    expect(row).toBeInTheDocument();
  });

  it("shows the Books tab: book charts, reading now, recap, and no watch figures", async () => {
    mockApi({ "GET /api/stats": { status: 200, body: bookStats() } });
    renderView("/read/stats?type=book&year=2024");
    expect(
      await screen.findByRole("heading", { name: "2024 recap" }),
    ).toBeInTheDocument();
    expect(screen.getByText("You finished 4 books in 2024.")).toBeInTheDocument();
    expect(screen.getByText("You read 1344 pages.")).toBeInTheDocument();
    expect(screen.getByText("Your top book genre was Sci-Fi.")).toBeInTheDocument();
    expect(
      screen.getByText("Your highest rated book was Rocket (80/100)."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Your busiest reading month was Feb 2024."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", {
        name: /Books finished per month in 2024.*Feb 2024: 2/,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", {
        name: /Pages read per month in 2024.*Jun 2024: 570/,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", {
        name: /Ratings of finished books \(mean 70\/100\)/,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /Top authors \(finished books\).*Herbert: 2/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Reading now" }),
    ).toBeInTheDocument();
    expect(screen.getByText("120 of 500 pages, 380 left")).toBeInTheDocument();
    expect(screen.getByText("Tie A")).toBeInTheDocument();
    expect(screen.getByText("474 pages")).toBeInTheDocument();
    expect(screen.getByText("Average pages (finished)")).toBeInTheDocument();
    expect(screen.getByText("Books finished")).toBeInTheDocument();
    expect(screen.queryByText("Time watched")).not.toBeInTheDocument();
    expect(screen.queryByText("Chapters read")).not.toBeInTheDocument();
    expect(screen.queryByText(/Units completed/)).not.toBeInTheDocument();
    expect(screen.queryByText("Score distribution")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "By category" })).not.toBeInTheDocument();
  });

  it("explains a book with no page count and says when more are in progress", async () => {
    mockApi({
      "GET /api/stats": {
        status: 200,
        body: bookStats({
          books: {
            ...bookStats().books,
            reading_count: 3,
            currently_reading: [
              { media_id: 9, title: "Unknown", progress: 10, pages: null, pages_left: null },
            ],
          },
        }),
      },
    });
    renderView("/read/stats?type=book");
    expect(await screen.findByText("10 pages read, length unknown")).toBeInTheDocument();
    expect(
      screen.getByText("Showing 1 of 3 books in progress."),
    ).toBeInTheDocument();
  });

  it("says when no book is in progress", async () => {
    mockApi({
      "GET /api/stats": {
        status: 200,
        body: bookStats({
          books: { ...bookStats().books, reading_count: 0, currently_reading: [] },
        }),
      },
    });
    renderView("/read/stats?type=book");
    expect(await screen.findByText("No book in progress.")).toBeInTheDocument();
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
