import { screen, within } from "@testing-library/react";
import { vi } from "vitest";
import { mockViewport, renderApp } from "@/test/utils";
import { rivalries, rivalryCell, setup, withCell, RIVALRY_PLAYERS } from "@/test/gamesStatsFixtures";
import { cellTone, describeCell, playerLabel } from "./rivalryFormat";

afterEach(() => vi.restoreAllMocks());

/** The cell where `row` (rows beat columns) meets `col`; columns are the player headers after the corner. */
function cellAt(table: HTMLElement, row: string, col: string): HTMLElement {
  const columns = within(table)
    .getAllByRole("columnheader")
    .slice(1)
    .map((h) => h.textContent);
  const tr = within(table)
    .getAllByRole("row")
    .find((r) => within(r).queryByRole("rowheader")?.textContent === row);
  if (!tr) throw new Error(`no row ${row}`);
  return within(tr).getAllByRole("cell")[columns.indexOf(col)]!;
}

describe("who beats whom matrix", () => {
  it("renders an accessible table with rows beating columns", async () => {
    setup();
    renderApp("/games/stats");
    const table = await screen.findByRole("table", { name: "Who beats whom" });
    expect(table.parentElement).toHaveClass("overflow-x-auto");
    // The corner, then one column per player; the application user is "(you)".
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "Row player",
      "Bob",
      "admin (you)",
      "Ann",
    ]);
    expect(within(table).getAllByRole("rowheader").map((h) => h.textContent)).toEqual(["Bob", "admin (you)", "Ann"]);

    // Bob beats admin 1-2 (one tie); admin beats Bob 2-1; Ann beats Bob 3-1.
    expect(within(cellAt(table, "Bob", "admin (you)")).getByText("1-2")).toBeInTheDocument();
    expect(within(cellAt(table, "Bob", "admin (you)")).getByText("1 tie")).toBeInTheDocument();
    expect(within(cellAt(table, "admin (you)", "Bob")).getByText("2-1")).toBeInTheDocument();
    expect(within(cellAt(table, "Ann", "Bob")).getByText("3-1")).toBeInTheDocument();
    // The diagonal has no record.
    expect(within(cellAt(table, "Ann", "Ann")).getByText("Same player")).toBeInTheDocument();
    // The full reading is on hover and for screen readers, not only the numbers.
    const detail = "admin (you) placed above Ann in 1, Ann above admin (you) in 1, tied in 1, 1 undecided. 4 plays together.";
    expect(cellAt(table, "admin (you)", "Ann")).toHaveAttribute("title", detail);
    expect(within(cellAt(table, "admin (you)", "Ann")).getByText(detail)).toBeInTheDocument();
  });

  it("marks only the pairs with fewer than 5 decided plays", async () => {
    // Every pair is below 5 decided plays in the history, so all six ordered pairs are marked.
    setup();
    renderApp("/games/stats");
    const table = await screen.findByRole("table", { name: "Who beats whom" });
    expect(within(table).getAllByText("few plays")).toHaveLength(6);
  });

  it("does not mark a pair with 5 decided plays", async () => {
    // admin v Bob with 5 decided plays: not marked. Bob v admin keeps its 4 and is still marked.
    setup(undefined, undefined, {
      status: 200,
      body: withCell(rivalries(), rivalryCell(1, 3, 3, 1, 1, 0)),
    });
    renderApp("/games/stats");
    const table = await screen.findByRole("table", { name: "Who beats whom" });
    expect(within(cellAt(table, "admin (you)", "Bob")).queryByText("few plays")).toBeNull();
    expect(within(cellAt(table, "Bob", "admin (you)")).getByText("few plays")).toBeInTheDocument();
    expect(within(table).getAllByText("few plays")).toHaveLength(5);
  });

  it("lists the closest rivalries as text, most plays first", async () => {
    setup();
    renderApp("/games/stats");
    const list = await screen.findByRole("list", { name: "Closest rivalries" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Bob and admin (you)");
    expect(items[0]).toHaveTextContent(
      "5 plays together: Bob placed above admin (you) 1 times, admin (you) above Bob 2 times, 1 tied",
    );
    expect(items[2]).toHaveTextContent("4 plays together");
    expect(within(list).getAllByText("few plays")).toHaveLength(3);
  });

  it("sends the page filters to the matrix request", async () => {
    const seen: URL[] = [];
    setup(undefined, undefined, (req) => {
      seen.push(new URL(req.url));
      return { status: 200, body: rivalries() };
    });
    renderApp("/games/stats?year=2026&game=10&group=1&kind=board");
    await screen.findByRole("table", { name: "Who beats whom" });
    const url = seen[seen.length - 1]!;
    expect(url.searchParams.get("year")).toBe("2026");
    expect(url.searchParams.get("game_id")).toBe("10");
    expect(url.searchParams.get("group_id")).toBe("1");
    expect(url.searchParams.get("kind")).toBe("board");
  });

  it("keeps the rest of the page when the matrix fails", async () => {
    setup(undefined, undefined, { status: 500, body: { error: { code: "x", message: "matrix broke" } } });
    renderApp("/games/stats");
    expect(await screen.findByRole("alert")).toHaveTextContent("matrix broke");
    expect(screen.getByLabelText("Overview")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Head to head" })).toBeInTheDocument();
  });

  it("says so when there are fewer than two players", async () => {
    setup(undefined, undefined, {
      status: 200,
      body: rivalries({ players: [RIVALRY_PLAYERS[1]], cells: [], top_rivalries: [] }),
    });
    renderApp("/games/stats");
    expect(await screen.findByText("Two or more players are needed for a rivalry.")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Who beats whom" })).toBeNull();
  });

  it("renders the matrix at a phone width too", async () => {
    mockViewport({ narrow: true, touch: true });
    setup();
    renderApp("/games/stats");
    expect(await screen.findByRole("table", { name: "Who beats whom" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Closest rivalries" })).toBeInTheDocument();
  });
});

describe("matrix helpers", () => {
  it("shades by the wins share of decided plays, neutral without a decision", () => {
    expect(cellTone({ wins: 0, losses: 0, decided_plays: 0 })).toContain("bg-slate-100");
    expect(cellTone({ wins: 2, losses: 2, decided_plays: 4 })).toContain("bg-slate-100");
    // Light: a lead that is not clear (wins share between 1 in 4 and 3 in 4).
    expect(cellTone({ wins: 2, losses: 1, decided_plays: 4 })).toBe("bg-[#0072B2]/20");
    expect(cellTone({ wins: 2, losses: 3, decided_plays: 6 })).toBe("bg-[#E69F00]/20");
    // Strong: 3 in 4 or more, or 1 in 4 or fewer.
    expect(cellTone({ wins: 3, losses: 0, decided_plays: 4 })).toBe("bg-[#0072B2]/45");
    expect(cellTone({ wins: 0, losses: 4, decided_plays: 4 })).toBe("bg-[#E69F00]/45");
  });

  it("describes a cell in words and labels the application user", () => {
    const text = describeCell("Ann", "Bob", rivalryCell(2, 3, 3, 1, 0, 1));
    expect(text).toBe("Ann placed above Bob in 3, Bob above Ann in 1, tied in 0, 1 undecided. 5 plays together.");
    expect(playerLabel({ name: "admin", is_me: true })).toBe("admin (you)");
    expect(playerLabel({ name: "Ann", is_me: false })).toBe("Ann");
  });
});
