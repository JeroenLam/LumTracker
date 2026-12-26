import { screen, waitFor, within } from "@testing-library/react";
import { firstCol, last, playerRating, ratingStep, ratingsOut, setup } from "@/test/gamesStatsFixtures";
import { renderApp } from "@/test/utils";
import { formatChange } from "./statsFormat";
import { isLowRatingSample } from "./sampleSize";

const PLAYER_PAGE = "/games/players/2/stats";

/** The section of a heading, found by its name, once its data has loaded (no spinner left in it). */
async function section(name: string): Promise<HTMLElement> {
  const heading = await screen.findByRole("heading", { name });
  const sec = heading.closest("section") as HTMLElement;
  await waitFor(() => expect(within(sec).queryByRole("status")).toBeNull());
  return sec;
}

/** Ann's rating history from the fixture, as the ratings and changes of four plays. */
const ANN_STEPS = [
  ratingStep(101, "2026-01-01T10:00:00Z", 1516, 16),
  ratingStep(102, "2026-01-02T10:00:00Z", 1500, -16),
  ratingStep(103, "2026-01-03T10:00:00Z", 1516, 16),
  ratingStep(104, "2026-01-04T10:00:00Z", 1515.2, -0.8),
];

describe("rating change format", () => {
  it("signs a gain, shows a loss and zero with one decimal, and a dash when there is no change", () => {
    expect(formatChange(16)).toBe("+16.0");
    expect(formatChange(-1.5)).toBe("-1.5");
    expect(formatChange(0)).toBe("0.0");
    expect(formatChange(null)).toBe("–");
  });
});

describe("player rating section", () => {
  it("shows the rating, the change over the period, the rated plays and a chart of the history", async () => {
    setup();
    renderApp(PLAYER_PAGE);
    const sec = await section("Ann rating");

    expect(sec.textContent).toContain("1515.2");
    expect(sec.textContent).toContain("Starts at 1500");
    expect(sec.textContent).toContain("+15.2");
    expect(sec.textContent).toContain("Rated plays");
    // Four rated plays is fewer than five: the rating is marked, and still shown.
    expect(within(sec).getByText("few plays")).toBeInTheDocument();
  });

  it("draws the rating after each play in the chart's text alternative, oldest first", async () => {
    setup();
    renderApp(PLAYER_PAGE);
    const sec = await section("Ann rating");
    const chart = within(sec).getByRole("img", {
      name: /Rating of Ann over time/,
    });
    expect(chart.getAttribute("aria-label")).toBe(
      "Rating of Ann over time. 4 rated plays, from 1516.0 to 1515.2, lowest 1500.0, highest 1516.0.",
    );
    // The same values in the data table disclosure.
    const table = within(sec).getByRole("table", {
      name: "Rating of Ann over time",
    });
    const ratings = within(table)
      .getAllByRole("row")
      .slice(1)
      .map((row) => within(row).getByRole("cell").textContent);
    expect(ratings).toEqual(ANN_STEPS.map((s) => s.rating.toFixed(1)));
  });

  it("marks a rating that rests on fewer rated plays than the threshold, and keeps the figure", async () => {
    const few = ratingsOut({
      players: [playerRating(2, "Ann", 1516, 3, 16, ANN_STEPS.slice(0, 3))],
    });
    setup(undefined, undefined, undefined, { status: 200, body: few });
    renderApp(PLAYER_PAGE);
    const sec = await section("Ann rating");
    expect(within(sec).getByText("few plays")).toBeInTheDocument();
    expect(sec.textContent).toContain("1516.0");
  });

  it("says a player with no rated play has no rating yet, and draws no chart", async () => {
    const unrated = ratingsOut({
      players: [playerRating(2, "Ann", null, 0, null)],
    });
    setup(undefined, undefined, undefined, { status: 200, body: unrated });
    renderApp(PLAYER_PAGE);
    const sec = await section("Ann rating");
    expect(sec.textContent).toContain("No rated plays yet.");
    expect(within(sec).queryByRole("img")).toBeNull();
  });

  it("notes when the chart is downsampled", async () => {
    const sampled = ratingsOut({
      players: [
        {
          ...playerRating(2, "Ann", 1515.2, 4, 15.2, ANN_STEPS),
          history_total: 300,
          history_sampled: true,
        },
      ],
    });
    setup(undefined, undefined, undefined, { status: 200, body: sampled });
    renderApp(PLAYER_PAGE);
    const sec = await section("Ann rating");
    expect(sec.textContent).toContain("The chart shows 4 of 300 rated plays, evenly spaced.");
  });
});

describe("game ratings section", () => {
  it("ranks everyone in the filtered plays by rating, highest first, unrated players last", async () => {
    setup();
    renderApp("/games/stats/games");
    const sec = await section("Ratings");
    const table = within(sec).getByRole("table", { name: "Player ratings" });
    expect(firstCol(table)).toEqual(["Ann", "admin", "Bob"]);

    const bob = within(table).getByRole("rowheader", { name: "Bob" }).closest("tr") as HTMLElement;
    expect(bob.textContent).toContain("–"); // no rating, no change
    const ann = within(table).getByRole("rowheader", { name: "Ann" }).closest("tr") as HTMLElement;
    expect(ann.textContent).toContain("1515.2");
    expect(ann.textContent).toContain("+15.2");
  });

  it("applies the page filters to the request", async () => {
    const seen: URL[] = [];
    setup(undefined, undefined, undefined, (req) => {
      seen.push(new URL(req.url));
      return { status: 200, body: ratingsOut() };
    });
    renderApp("/games/stats/games?year=2026&kind=board");
    await section("Ratings");
    const url = last(seen);
    expect(url.searchParams.get("year")).toBe("2026");
    expect(url.searchParams.get("kind")).toBe("board");
    expect(url.searchParams.has("player_id")).toBe(false);
  });

  it("says when no play matches the filters", async () => {
    setup(undefined, undefined, undefined, {
      status: 200,
      body: ratingsOut({ players: [], by_game: [], plays_used: 0 }),
    });
    renderApp("/games/stats/games");
    const sec = await section("Ratings");
    expect(sec.textContent).toContain("No plays match these filters.");
  });
});

describe("low-sample rating threshold", () => {
  it("is five rated plays; no rated play is not marked", () => {
    expect(isLowRatingSample(0)).toBe(false);
    expect(isLowRatingSample(1)).toBe(true);
    expect(isLowRatingSample(4)).toBe(true);
    expect(isLowRatingSample(5)).toBe(false);
  });
});
