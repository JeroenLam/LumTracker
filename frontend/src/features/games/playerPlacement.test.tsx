import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { annPlacement, emptyPlacement, last, setup, stats } from "@/test/gamesStatsFixtures";
import { mockViewport, renderApp } from "@/test/utils";

const PLAYER_PAGE = "/games/players/2/stats";

/** The placement section of the player page, found by its heading. */
async function placementSection() {
  await screen.findByRole("heading", { name: "Player stats: Ann" });
  const heading = await screen.findByRole("heading", { name: "Where Ann places" });
  return heading.closest("section") as HTMLElement;
}

/** The bin counts read back from a chart's accessible summary, in bin order. */
const countsOf = (summary: string) => Array.from(summary.matchAll(/\d\.\d–\d\.\d: (\d+)/g), (m) => Number(m[1]));

describe("player placement section", () => {
  it("shows the summary figures and the normalised placement histogram", async () => {
    setup();
    renderApp(PLAYER_PAGE);
    const section = await placementSection();

    expect(within(section).getByText("Plays with a placement")).toBeInTheDocument();
    expect(section.textContent).toContain("Not counted: 1 with no order, 1 cooperative");
    expect(section.textContent).toContain("0.42"); // average normalised, 2 decimals
    expect(section.textContent).toContain("1.83"); // average raw
    expect(section.textContent).toContain("Of 3 players on average");
    expect(section.textContent).toContain("0 = first, 1 = last");
    // The average is also drawn on a scale with first and last at its ends.
    expect(section.textContent).toContain("first");
    expect(section.textContent).toContain("last");
  });

  it("draws the ten bins from the payload, each with its range and count in the text alternative", async () => {
    setup();
    renderApp(PLAYER_PAGE);
    const section = await placementSection();
    const chart = within(section).getByRole("img", { name: /Normalised placement \(0 = first, 1 = last\)/ });
    const summary = chart.getAttribute("aria-label") ?? "";
    expect(summary).toContain("0.0–0.1: 2");
    expect(summary).toContain("0.9–1.0: 1");
    expect(countsOf(summary)).toEqual([2, 0, 1, 0, 0, 1, 0, 1, 0, 1]);
    expect(countsOf(summary)).toEqual(annPlacement().histogram.map((b) => b.plays));
  });

  it("gives the per-player-count view: count, average, win rate and a histogram for each", async () => {
    setup();
    renderApp(PLAYER_PAGE);
    const section = await placementSection();
    const list = within(section).getByRole("list", { name: "Placement by player count" });
    const cards = within(list).getAllByRole("listitem");
    expect(cards.map((c) => c.querySelector("h3")?.textContent)).toEqual([
      "2 players",
      "3 players",
      "4 players",
      "5 players",
      "6+ players",
    ]);

    const two = cards[0]!;
    expect(two.textContent).toContain("0.33");
    expect(two.textContent).toContain("66.7%");
    const hist = within(two).getByRole("img", { name: /Placement histogram for 2 players/ });
    expect(countsOf(hist.getAttribute("aria-label") ?? "")).toEqual([2, 0, 0, 0, 1]);
    // Three plays is not few; one play is.
    expect(two.textContent).not.toContain("few plays");
    expect(cards[1]!.textContent).toContain("few plays");
    expect(cards[1]!.textContent).toContain("0.75");

    // The open-ended bucket has no play: it says so, with no histogram.
    const six = cards[4]!;
    expect(six.textContent).toContain("No used plays with 6 or more players.");
    expect(within(six).queryByRole("img")).toBeNull();
  });

  it("sorts the per-game table, most used plays first, and marks a game with few placement plays", async () => {
    setup();
    renderApp(PLAYER_PAGE);
    const section = await placementSection();
    const table = within(section).getByRole("table", { name: "Placement per game" });
    const rows = () => within(table).getAllByRole("row").slice(1);
    const name = (i: number) => within(rows()[i]!).getByRole("rowheader").textContent;
    const cells = (i: number) => within(rows()[i]!).getAllByRole("cell").map((c) => c.textContent);

    // Azul (4 used plays) then Brass (2).
    expect(name(0)).toBe("Azul");
    expect(cells(0)).toEqual(["4", "0.25", "50%"]);
    expect(name(1)).toBe("Brass");
    expect(cells(1)[1]).toContain("0.75");
    expect(cells(1)[1]).toContain("few plays");

    // Average placement: the first click sorts descending (Brass, 0.75 first), the second ascending.
    await userEvent.click(within(table).getByRole("button", { name: /Average placement/ }));
    expect(name(0)).toBe("Brass");
    await userEvent.click(within(table).getByRole("button", { name: /Average placement/ }));
    expect(name(0)).toBe("Azul");
  });

  it("sets the game filter when a game in the placement table is picked", async () => {
    setup();
    const { router } = renderApp(PLAYER_PAGE);
    const section = await placementSection();
    await userEvent.click(within(section).getByRole("button", { name: "Show stats for Brass only" }));
    expect(router.state.location.pathname).toBe(PLAYER_PAGE);
    expect(new URLSearchParams(router.state.location.search).get("game")).toBe("11");
  });

  it("requests the placements with every filter from the URL", async () => {
    const seen: URL[] = [];
    setup(undefined, (req) => {
      seen.push(new URL(req.url));
      return { status: 200, body: annPlacement() };
    });
    renderApp(`${PLAYER_PAGE}?year=2025&game=10&group=1&kind=board`);
    await placementSection();
    const q = last(seen).searchParams;
    expect(last(seen).pathname).toBe("/api/games/players/2/placements");
    expect([q.get("year"), q.get("game_id"), q.get("group_id"), q.get("kind")]).toEqual(["2025", "10", "1", "board"]);
  });

  it("says there is no placement yet, and why, when no play has an order", async () => {
    setup(undefined, {
      status: 200,
      body: { ...emptyPlacement(2), name: "Ann", skipped: { no_order: 2, cooperative: 1, solo: 0 } },
    });
    renderApp(PLAYER_PAGE);
    const section = await placementSection();
    expect(within(section).getByText("No plays with a placement yet.")).toBeInTheDocument();
    expect(section.textContent).toContain("Plays here not counted: 2 with no order, 1 cooperative.");
    expect(within(section).queryByRole("img", { name: /Normalised placement/ })).toBeNull();
    expect(within(section).queryByRole("table", { name: "Placement per game" })).toBeNull();
  });

  it("shows an error for the placements without hiding the rest of the page", async () => {
    setup(undefined, { status: 500, body: { error: { code: "internal", message: "Placements failed" } } });
    renderApp(PLAYER_PAGE);
    const section = await placementSection();
    expect(await within(section).findByRole("alert")).toHaveTextContent("Placements failed");
    expect(screen.getByRole("table", { name: "Stats per game" })).toBeInTheDocument();
    expect(screen.getByLabelText("Player overview")).toBeInTheDocument();
  });

  it("shows the per-game placement as stacked cards on a phone", async () => {
    mockViewport({ narrow: true, touch: true });
    setup();
    renderApp(PLAYER_PAGE);
    const section = await placementSection();
    const list = within(section).getByRole("list", { name: "Placement per game" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
  });

  it("is not shown when the player has no row in the stats (no plays under the filters)", async () => {
    setup({ status: 200, body: stats({ players: [], head_to_head: [], by_game: [] }) });
    renderApp(`${PLAYER_PAGE}?year=2020`);
    expect(await screen.findByText("Ann has no plays that match these filters.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Where Ann places" })).toBeNull();
  });
});
