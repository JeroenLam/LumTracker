import { screen, within, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { mockApi, renderApp, status, user } from "@/test/utils";
import type { Wrapped } from "./api";
import { countOf, CATEGORY_INFO, monthNames } from "./format";

const signedIn = { "GET /api/auth/status": status({ authenticated: true, user }) };

const ZERO = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];

/** Neutral sample data: counts only, no titles. */
const WRAPPED_2025: Wrapped = {
  year: 2025,
  years: [2025, 2024],
  categories: [
    { category: "anime", total: 30, months: [0, 0, 5, 20, 5, 0, 0, 0, 0, 0, 0, 0], busiest_month: 4 },
    { category: "series", total: 0, months: ZERO, busiest_month: null },
    { category: "movie", total: 1, months: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1], busiest_month: 12 },
    { category: "manga", total: 0, months: ZERO, busiest_month: null },
    { category: "book", total: 120, months: [10, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 110], busiest_month: 12 },
    { category: "game", total: 0, months: ZERO, busiest_month: null },
  ],
};

const WRAPPED_2024: Wrapped = {
  year: 2024,
  years: [2025, 2024],
  categories: WRAPPED_2025.categories.map((c) => ({ ...c, total: 0, months: ZERO, busiest_month: null })),
};

/** The API answers the year asked for; `years` is the same list either way. */
function api(seen: string[] = []) {
  return mockApi({
    ...signedIn,
    "GET /api/wrapped": (req) => {
      const raw = new URL(req.url).searchParams.get("year");
      seen.push(raw ?? "");
      if (raw === "2024") return { status: 200, body: WRAPPED_2024 };
      return { status: 200, body: WRAPPED_2025 };
    },
  });
}

describe("Wrapped page", () => {
  it("requests the year from the URL", async () => {
    const seen: string[] = [];
    api(seen);
    renderApp("/wrapped?year=2024");
    await screen.findByRole("heading", { name: "Wrapped" });
    expect(seen).toContain("2024");
    expect(screen.getByRole("combobox", { name: "Year" })).toHaveValue("2024");
  });

  it("shows the newest year when the URL has none and keeps it in the URL", async () => {
    const seen: string[] = [];
    api(seen);
    const { router } = renderApp("/wrapped");
    await screen.findByRole("heading", { name: "Wrapped" });
    await waitFor(() => expect(router.state.location.search).toBe("?year=2025"));
    expect(screen.getByRole("combobox", { name: "Year" })).toHaveValue("2025");
  });

  it("lists only the years the API returns", async () => {
    api();
    renderApp("/wrapped?year=2025");
    const select = await screen.findByRole("combobox", { name: "Year" });
    const options = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["2025", "2024"]);
  });

  it("shows each category total and its busiest month", async () => {
    api();
    renderApp("/wrapped?year=2025");
    const names = monthNames();
    const anime = await screen.findByTestId("wrapped-card-anime");
    expect(within(anime).getByText(countOf(30, CATEGORY_INFO.anime.unit))).toBeInTheDocument();
    expect(within(anime).getByText(`Busiest: ${names.long[3]}, 20 episodes`)).toBeInTheDocument();

    const book = screen.getByTestId("wrapped-card-book");
    expect(within(book).getByText("120 pages")).toBeInTheDocument();
    expect(within(book).getByText(`Busiest: ${names.long[11]}, 110 pages`)).toBeInTheDocument();
  });

  it("uses the singular unit for a busiest month with one item", async () => {
    api();
    renderApp("/wrapped?year=2025");
    const movies = await screen.findByTestId("wrapped-card-movie");
    expect(within(movies).getByText(`Busiest: ${monthNames().long[11]}, 1 movie`)).toBeInTheDocument();
  });

  it("shows a note instead of a chart for a category with no activity", async () => {
    api();
    renderApp("/wrapped?year=2025");
    const series = await screen.findByTestId("wrapped-card-series");
    expect(within(series).getByText("Nothing in 2025.")).toBeInTheDocument();
    expect(within(series).queryByRole("img")).not.toBeInTheDocument();
    expect(within(series).queryByText(/Busiest/)).not.toBeInTheDocument();
  });

  it("shows a chart for a category with activity", async () => {
    api();
    renderApp("/wrapped?year=2025");
    const anime = await screen.findByTestId("wrapped-card-anime");
    expect(within(anime).getByRole("img")).toHaveAccessibleName(/Anime by month in 2025/);
  });

  it("shows the totals highlight row", async () => {
    api();
    renderApp("/wrapped?year=2025");
    const highlights = await screen.findByTestId("wrapped-highlights");
    expect(within(highlights).getByText("151")).toBeInTheDocument();
    expect(within(highlights).getByText("3 of 6")).toBeInTheDocument();
    expect(within(highlights).getByText(monthNames().long[11] ?? "")).toBeInTheDocument();
  });

  it("shows a neutral message when nothing is recorded in any year", async () => {
    mockApi({
      ...signedIn,
      "GET /api/wrapped": {
        status: 200,
        body: { year: 2025, years: [], categories: WRAPPED_2024.categories },
      },
    });
    renderApp("/wrapped?year=2025");
    expect(await screen.findByText(/No activity is recorded yet/)).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Year" })).not.toBeInTheDocument();
  });

  it("moves to the newest year with activity when the URL year has none", async () => {
    api();
    const { router } = renderApp("/wrapped?year=1999");
    await screen.findByRole("heading", { name: "Wrapped" });
    await waitFor(() => expect(router.state.location.search).toBe("?year=2025"));
  });
});
