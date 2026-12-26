import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "@/test/utils";
import { firstCol, last, overallOut, overallRow, setup } from "@/test/gamesStatsFixtures";

/** The overall table, read as rows of cell texts (the player name first). */
function rowsOf(table: HTMLElement) {
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((r) => Array.from(r.querySelectorAll("th,td")).map((c) => c.textContent ?? ""));
}

const header = (table: HTMLElement, name: RegExp) => within(table).getByRole("button", { name });
const columnHeader = (table: HTMLElement, name: RegExp) =>
  within(table).getByRole("columnheader", { name });

describe("overall stats page", () => {
  it("is the current tab on its route, and the tab bar lists it last", async () => {
    setup();
    renderApp("/games/stats/overall");
    await screen.findByRole("table", { name: "Overall stats per player" });
    const nav = screen.getByRole("navigation", { name: "Stats pages" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((a) => [a.textContent, a.getAttribute("href"), a.getAttribute("aria-current")])).toEqual([
      ["My stats", "/games/stats", null],
      ["Game stats", "/games/stats/games", null],
      ["Player stats", "/games/stats/players", null],
      ["Overall", "/games/stats/overall", "page"],
    ]);
  });

  it("renders a row per player with the figures, the position to two decimals and the favourite game", async () => {
    setup();
    renderApp("/games/stats/overall");
    const table = await screen.findByRole("table", { name: "Overall stats per player" });
    expect(firstCol(table)).toEqual(["admin (you)", "Ann", "Bob"]);
    expect(rowsOf(table)).toEqual([
      ["admin (you)", "12", "5", "2", "2", "55.6%", "2.10", "Azul (9 plays)"],
      ["Ann", "10", "1", "3", "2", "16.7%", "4.25", "Azul (8 plays)"],
      ["Bob", "3", "0", "0", "0", "–", "–", "Pandemic (3 plays)"],
    ]);
  });

  it("shows a dash for a null position, win rate and favourite game", async () => {
    setup(undefined, undefined, undefined, undefined, {
      status: 200,
      body: overallOut({
        players: [
          overallRow(4, "Dee", { plays: 1, average_position_8: null, win_rate: null, favourite_game: null }),
        ],
      }),
    });
    renderApp("/games/stats/overall");
    const table = await screen.findByRole("table", { name: "Overall stats per player" });
    expect(rowsOf(table)).toEqual([["Dee", "1", "0", "0", "0", "–", "–", "–"]]);
  });

  it("sorts by each column from its header, with aria-sort, and keeps null values last", async () => {
    setup();
    renderApp("/games/stats/overall");
    const table = await screen.findByRole("table", { name: "Overall stats per player" });
    // Default: the server order, plays descending.
    expect(columnHeader(table, /Plays/)).toHaveAttribute("aria-sort", "descending");
    expect(columnHeader(table, /Player/)).toHaveAttribute("aria-sort", "none");

    await userEvent.click(header(table, /Average position/));
    expect(columnHeader(table, /Average position/)).toHaveAttribute("aria-sort", "descending");
    expect(firstCol(table)).toEqual(["Ann", "admin (you)", "Bob"]);
    await userEvent.click(header(table, /Average position/));
    expect(columnHeader(table, /Average position/)).toHaveAttribute("aria-sort", "ascending");
    expect(firstCol(table)).toEqual(["admin (you)", "Ann", "Bob"]);

    await userEvent.click(header(table, /^Player/));
    expect(firstCol(table)).toEqual(["Bob", "Ann", "admin (you)"]);
    await userEvent.click(header(table, /^Player/));
    expect(firstCol(table)).toEqual(["admin (you)", "Ann", "Bob"]);

    await userEvent.click(header(table, /^Losses/));
    expect(firstCol(table)).toEqual(["Ann", "admin (you)", "Bob"]);

    await userEvent.click(header(table, /^Win rate/));
    expect(firstCol(table)).toEqual(["admin (you)", "Ann", "Bob"]);
    await userEvent.click(header(table, /^Win rate/));
    expect(firstCol(table)).toEqual(["Ann", "admin (you)", "Bob"]);

    await userEvent.click(header(table, /^Favourite game/));
    expect(firstCol(table)).toEqual(["Bob", "admin (you)", "Ann"]);
    await userEvent.click(header(table, /^Favourite game/));
    expect(firstCol(table)).toEqual(["admin (you)", "Ann", "Bob"]);
  });

  it("keeps the filters when switching to it, and sends them to the API", async () => {
    const urls = setup();
    const { router } = renderApp("/games/stats?year=2026&kind=board&group=1");
    await screen.findByRole("table", { name: "Head to head" });
    await userEvent.click(screen.getByRole("link", { name: "Overall" }));
    await screen.findByRole("table", { name: "Overall stats per player" });
    expect(router.state.location.pathname).toBe("/games/stats/overall");
    expect(router.state.location.search).toBe("?year=2026&group=1&kind=board");
    await waitFor(() => expect(last(urls).searchParams.get("kind")).toBe("board"));
    expect(last(urls).searchParams.get("year")).toBe("2026");
    expect(await screen.findByRole("combobox", { name: "Period" })).toHaveValue("2026");
  });

  it("says so when no play matches the filters", async () => {
    setup(undefined, undefined, undefined, undefined, { status: 200, body: overallOut({ players: [] }) });
    renderApp("/games/stats/overall?year=2020");
    expect(await screen.findByText("No plays match these filters.")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Overall stats per player" })).toBeNull();
  });
});
