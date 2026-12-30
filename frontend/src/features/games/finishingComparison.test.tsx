import { screen, within } from "@testing-library/react";
import { comparisonsOut, last, setup } from "@/test/gamesStatsFixtures";
import { renderApp } from "@/test/utils";

/** The finishing-comparison section of a page, found by its heading. */
async function section(heading: string) {
  const h = await screen.findByRole("heading", { name: heading });
  return h.closest("section") as HTMLElement;
}

describe("finishing comparisons on the player page", () => {
  it("shows, for each other player, how often they finished above and below this player", async () => {
    setup();
    renderApp("/games/players/2/stats");
    await section("Finishing against Ann");
    const table = await screen.findByRole("table", {
      name: "Finishing comparisons with Ann",
    });
    const cells = within(table)
      .getAllByRole("cell")
      .map((c) => c.textContent);
    // Me against Ann: 4 shared plays, me above Ann in 2 (50%), below in 1 (25%), level in 1.
    expect(within(table).getByText("admin")).toBeInTheDocument();
    expect(cells).toEqual(["4", "2 (50%)", "1 (25%)", "1"]);
  });

  it("says which shared plays were left out, and why", async () => {
    setup();
    renderApp("/games/players/2/stats");
    await screen.findByText(/Left out: 1 cooperative\./);
  });

  it("requests the comparisons with the filters from the URL", async () => {
    const seen: URL[] = [];
    setup(undefined, undefined, undefined, undefined, undefined, (req) => {
      seen.push(new URL(req.url));
      return { status: 200, body: comparisonsOut(2) };
    });
    renderApp("/games/players/2/stats?year=2025&game=10");
    await screen.findByRole("table", {
      name: "Finishing comparisons with Ann",
    });
    const req = last(seen);
    expect(req.pathname).toBe("/api/games/players/2/comparisons");
    expect([
      req.searchParams.get("year"),
      req.searchParams.get("game_id"),
    ]).toEqual(["2025", "10"]);
  });
});

describe("finishing comparisons on my stats page", () => {
  it("shows how often each player finished above and below me", async () => {
    setup();
    renderApp("/games/stats");
    await section("Finishing against you");
    const table = await screen.findByRole("table", {
      name: "Finishing comparisons with you",
    });
    const cells = within(table)
      .getAllByRole("cell")
      .map((c) => c.textContent);
    // Ann against me: 4 shared plays, Ann above me in 1 (25%), below in 2 (50%), level in 1.
    expect(within(table).getByText("Ann")).toBeInTheDocument();
    expect(cells).toEqual(["4", "1 (25%)", "2 (50%)", "1"]);
  });
});
