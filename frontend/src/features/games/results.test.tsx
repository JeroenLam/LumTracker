import { screen, within } from "@testing-library/react";
import { renderApp } from "@/test/utils";
import { last, setup, stats } from "@/test/gamesStatsFixtures";

describe("win-loss results page", () => {
  it("shows only wins, losses, draws and win rates", async () => {
    setup();
    renderApp("/games/results");
    const dl = await screen.findByLabelText("Results overview");
    const text = dl.textContent ?? "";
    expect(text).toContain("Wins");
    expect(text).toContain("Losses");
    expect(text).toContain("Draws");
    expect(text).toContain("Win rate");
    expect(text).not.toContain("Hours");
    expect(text).not.toContain("Plays");
    expect(screen.queryByText("Who beats whom")).not.toBeInTheDocument();
    expect(screen.queryByText("Ratings")).not.toBeInTheDocument();
    expect(screen.queryByText("Activity")).not.toBeInTheDocument();
  });

  it("lists each game and each opponent with the record and rate", async () => {
    setup();
    renderApp("/games/results");
    const games = await screen.findByRole("table", { name: "Results by game" });
    expect(within(games).getByRole("columnheader", { name: /Win rate/ })).toBeInTheDocument();
    expect(within(games).getByText("Azul")).toBeInTheDocument();
    const opponents = screen.getByRole("table", { name: "Results against each player" });
    expect(within(opponents).getByText("Ann")).toBeInTheDocument();
  });

  it("sends the same filters as the game stats page", async () => {
    const urls = setup();
    renderApp("/games/results?year=2026&kind=board");
    await screen.findByLabelText("Results overview");
    expect(last(urls).searchParams.get("year")).toBe("2026");
    expect(last(urls).searchParams.get("kind")).toBe("board");
  });

  it("says so when no play matches", async () => {
    setup({ status: 200, body: stats({ totals: { ...stats().totals, plays: 0 }, head_to_head: [], by_game: [] }) });
    renderApp("/games/results");
    expect(await screen.findByText("No plays yet. Log a play to see your results.")).toBeInTheDocument();
  });

  it("links from the game stats page and back", async () => {
    setup();
    renderApp("/games/stats");
    const link = await screen.findByRole("link", { name: "Win-loss summary" });
    expect(link).toHaveAttribute("href", "/games/results");
  });
});
