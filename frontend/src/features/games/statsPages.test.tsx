import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockViewport, renderApp } from "@/test/utils";
import { firstCol, last, setup, stats } from "@/test/gamesStatsFixtures";

/** The tab bar, read as a list of [label, href, current] rows. */
function tabs() {
  const nav = screen.getByRole("navigation", { name: "Stats pages" });
  return within(nav)
    .getAllByRole("link")
    .map((a) => [a.textContent, a.getAttribute("href"), a.getAttribute("aria-current")]);
}

describe("stats tab bar", () => {
  it("has the four stats pages, with My stats current on the main page", async () => {
    setup();
    renderApp("/games/stats");
    await screen.findByRole("table", { name: "Head to head" });
    expect(tabs()).toEqual([
      ["My stats", "/games/stats", "page"],
      ["Game stats", "/games/stats/games", null],
      ["Player stats", "/games/stats/players", null],
      ["Overall", "/games/stats/overall", null],
    ]);
  });

  it("marks the game stats tab on the game stats page", async () => {
    setup();
    renderApp("/games/stats/games");
    await screen.findByRole("table", { name: "Stats per game" });
    expect(tabs()[1]).toEqual(["Game stats", "/games/stats/games", "page"]);
    expect(tabs()[0]![2]).toBeNull();
  });

  it("wraps on a phone so every tab stays reachable", async () => {
    mockViewport({ narrow: true, touch: true });
    setup();
    renderApp("/games/stats");
    const nav = await screen.findByRole("navigation", { name: "Stats pages" });
    expect(nav.className).toContain("flex-wrap");
    expect(within(nav).getAllByRole("link").every((a) => a.className.includes("min-h-11"))).toBe(true);
  });

  it("keeps the filters when switching pages and sends them to the API", async () => {
    const urls = setup();
    const { router } = renderApp("/games/stats?year=2026&kind=board&group=1");
    await screen.findByRole("table", { name: "Head to head" });
    await userEvent.click(screen.getByRole("link", { name: "Game stats" }));
    await screen.findByRole("table", { name: "Stats per game" });
    expect(router.state.location.pathname).toBe("/games/stats/games");
    expect(new URLSearchParams(router.state.location.search).get("year")).toBe("2026");
    expect(new URLSearchParams(router.state.location.search).get("kind")).toBe("board");
    await waitFor(() => expect(last(urls).searchParams.get("kind")).toBe("board"));
    expect(last(urls).searchParams.get("year")).toBe("2026");

    await userEvent.click(screen.getByRole("link", { name: "Player stats" }));
    await screen.findByRole("table", { name: "Stats per player" });
    expect(router.state.location.pathname).toBe("/games/stats/players");
    expect(router.state.location.search).toBe("?year=2026&group=1&kind=board");
    expect(await screen.findByRole("combobox", { name: "Period" })).toHaveValue("2026");
  });

  it("changes a filter on a page and keeps it on the other tabs", async () => {
    setup();
    const { router } = renderApp("/games/stats/games");
    await screen.findByRole("table", { name: "Stats per game" });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Period" }), "2025");
    await userEvent.click(screen.getByRole("link", { name: "My stats" }));
    await screen.findByRole("table", { name: "Head to head" });
    expect(router.state.location.pathname).toBe("/games/stats");
    expect(router.state.location.search).toBe("?year=2025");
  });
});

describe("what each stats page shows", () => {
  it("shows the overview, head to head, groups and activity on My stats only", async () => {
    setup();
    renderApp("/games/stats");
    expect(await screen.findByLabelText("Overview")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Head to head" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Stats per group" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Plays per year/ })).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Stats per game" })).toBeNull();
    expect(screen.queryByRole("table", { name: "Who beats whom" })).toBeNull();
    expect(screen.queryByRole("table", { name: "Stats per player" })).toBeNull();
  });

  it("shows the per-game table, who beats whom and ratings on Game stats only", async () => {
    setup();
    renderApp("/games/stats/games");
    expect(await screen.findByRole("table", { name: "Stats per game" })).toBeInTheDocument();
    expect(await screen.findByRole("table", { name: "Who beats whom" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Ratings" })).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Head to head" })).toBeNull();
    expect(screen.queryByRole("img", { name: /Plays per year/ })).toBeNull();
  });

  it("does not show the old win-loss summary link any more", async () => {
    setup();
    renderApp("/games/stats");
    await screen.findByLabelText("Overview");
    expect(screen.queryByRole("link", { name: "Win-loss summary" })).toBeNull();
  });
});

describe("player stats list", () => {
  it("lists every player with their figures, and each name opens that player's stats with the filters kept", async () => {
    setup();
    const { router } = renderApp("/games/stats/players?year=2026");
    const table = await screen.findByRole("table", { name: "Stats per player" });
    expect(firstCol(table)).toEqual(["admin (you)", "Ann"]);
    const ann = within(table).getByRole("link", { name: "Ann" });
    expect(ann).toHaveAttribute("href", "/games/players/2/stats?year=2026");
    const cells = within(table).getAllByRole("row")[2]!;
    expect(cells).toHaveTextContent("10");
    expect(cells).toHaveTextContent("16.7%");
    await userEvent.click(ann);
    expect(router.state.location.pathname).toBe("/games/players/2/stats");
    expect(router.state.location.search).toBe("?year=2026");
  });

  it("sorts the players by win rate", async () => {
    setup();
    renderApp("/games/stats/players");
    const table = await screen.findByRole("table", { name: "Stats per player" });
    await userEvent.click(within(table).getByRole("button", { name: /Win rate/ }));
    expect(firstCol(table)).toEqual(["admin (you)", "Ann"]);
    await userEvent.click(within(table).getByRole("button", { name: /Win rate/ }));
    expect(firstCol(table)).toEqual(["Ann", "admin (you)"]);
  });

  it("says so when no play matches", async () => {
    setup({ status: 200, body: stats({ totals: { ...stats().totals, plays: 0 }, players: [], head_to_head: [], by_game: [] }) });
    renderApp("/games/stats/players?year=2020");
    expect(await screen.findByText("No plays match these filters.")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Stats per player" })).toBeNull();
  });
});

describe("redirects", () => {
  it("sends the old results page to My stats with the filters kept", async () => {
    setup();
    const { router } = renderApp("/games/results?year=2026&kind=board");
    expect(await screen.findByRole("table", { name: "Head to head" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/games/stats");
    expect(router.state.location.search).toBe("?year=2026&kind=board");
  });

  it("keeps the player redirect of the old opponent filter on My stats", async () => {
    setup();
    const { router } = renderApp("/games/stats?player=2&kind=web");
    await screen.findByRole("heading", { name: "Player stats: Ann" });
    expect(router.state.location.pathname).toBe("/games/players/2/stats");
    expect(router.state.location.search).toBe("?kind=web");
  });
});
