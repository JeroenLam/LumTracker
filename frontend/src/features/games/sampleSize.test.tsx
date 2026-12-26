import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ANN, BOB, CY, DEE, firstCol, gameStat, h2h, playerStat, setup, stats } from "@/test/gamesStatsFixtures";
import { renderApp } from "@/test/utils";
import { isLowSample, LOW_SAMPLE_MIN_DECIDED } from "./sampleSize";

const MARK = "few plays";
const TIP = "Why is this marked few plays?";

// Eve: five decided plays, exactly at the threshold, so her rates are not marked.
const EVE = h2h(6, "Eve", {
  plays_together: 5,
  competitive_plays: 5,
  decided_plays: 5,
  my_wins: 3,
  their_wins: 1,
  draws: 1,
  my_win_rate: 0.6,
  their_win_rate: 0.2,
  last_played_at: "2026-02-01T10:00:00Z",
});

const rowOf = (table: HTMLElement, name: string) =>
  within(table).getByRole("button", { name: new RegExp(`^${name}: show games$`) }).closest("tr")!;

describe("sample size threshold", () => {
  it("is five decided plays and marks only rates below it", () => {
    expect(LOW_SAMPLE_MIN_DECIDED).toBe(5);
    expect(isLowSample(null)).toBe(false); // no rate at all: nothing to mark
    expect(isLowSample(0)).toBe(false);
    expect(isLowSample(1)).toBe(true);
    expect(isLowSample(4)).toBe(true);
    expect(isLowSample(5)).toBe(false);
    expect(isLowSample(9)).toBe(false);
  });
});

describe("low-sample win rates on the game stats page", () => {
  it("marks head-to-head rates below the threshold, not the ones at it", async () => {
    setup({ status: 200, body: stats({ head_to_head: [ANN, BOB, EVE, CY, DEE] }) });
    renderApp("/games/stats");
    const table = await screen.findByRole("table", { name: "Head to head" });

    // Bob has 3 decided plays: both rates carry the marker.
    const bob = rowOf(table, "Bob");
    expect(within(bob).getAllByText(MARK)).toHaveLength(2);
    // Eve has exactly 5 decided plays: no marker. Ann (8) and Dee (none) have none either.
    expect(within(rowOf(table, "Eve")).queryByText(MARK)).toBeNull();
    expect(within(rowOf(table, "Ann")).queryByText(MARK)).toBeNull();
    // Cy has 2 decided plays, so her two rates are marked too: four markers in all.
    expect(within(rowOf(table, "Cy")).getAllByText(MARK)).toHaveLength(2);
    expect(within(table).getAllByText(MARK)).toHaveLength(4);
    expect(within(rowOf(table, "Dee")).queryByText(MARK)).toBeNull();
  });

  it("explains the marker in a tooltip that says the rate is not reliable yet", async () => {
    setup({ status: 200, body: stats({ head_to_head: [ANN, BOB] }) });
    renderApp("/games/stats");
    const table = await screen.findByRole("table", { name: "Head to head" });
    await userEvent.click(within(rowOf(table, "Bob")).getAllByRole("button", { name: TIP })[0]!);
    const tip = screen.getByRole("tooltip");
    expect(tip).toHaveTextContent("Based on 3 decided plays, fewer than 5");
    expect(tip).toHaveTextContent("not reliable yet");
  });

  it("marks the overview record when it rests on too few decided plays", async () => {
    setup({
      status: 200,
      body: stats({
        totals: { ...stats().totals, my_wins: 1, my_losses: 1, my_draws: 0, my_win_rate: 0.5 },
      }),
    });
    renderApp("/games/stats");
    const dl = await screen.findByLabelText("Overview");
    expect(within(dl).getByText(MARK)).toBeInTheDocument();
    expect(dl.textContent).toContain("50% win rate");
  });

  it("does not mark the overview record at the threshold", async () => {
    setup(); // 5-2-2: nine decided plays
    renderApp("/games/stats");
    const dl = await screen.findByLabelText("Overview");
    expect(within(dl).queryByText(MARK)).toBeNull();
  });

  it("marks per-game win rates below the threshold and leaves the rates unchanged", async () => {
    setup({
      status: 200,
      body: stats({
        by_game: [
          gameStat(10, "Azul", { plays: 6, my_plays: 6, my_wins: 2, my_losses: 1, my_draws: 1, my_win_rate: 0.5 }),
          gameStat(11, "Brass", { plays: 5, my_plays: 5, my_wins: 3, my_losses: 2, my_draws: 0, my_win_rate: 0.6 }),
        ],
      }),
    });
    renderApp("/games/stats/games");
    const table = await screen.findByRole("table", { name: "Stats per game" });
    const azul = within(table).getByRole("button", { name: "Show stats for Azul only" }).closest("tr")!;
    expect(within(azul).getByText(MARK)).toBeInTheDocument(); // 4 decided
    expect(azul.textContent).toContain("50%");
    const brass = within(table).getByRole("button", { name: "Show stats for Brass only" }).closest("tr")!;
    expect(within(brass).queryByText(MARK)).toBeNull(); // 5 decided, at the threshold
    expect(brass.textContent).toContain("60%");
  });

  it("keeps sorting by win rate and does not hide low-sample rows", async () => {
    setup({ status: 200, body: stats({ head_to_head: [ANN, BOB, CY, DEE] }) });
    renderApp("/games/stats");
    const table = await screen.findByRole("table", { name: "Head to head" });
    const names = () => firstCol(table).map((t) => t.replace(/^[▸▾]/, ""));
    await userEvent.click(within(table).getByRole("button", { name: /My win rate/ }));
    expect(names()).toEqual(["Cy", "Ann", "Bob", "Dee"]); // same order as without the marker
    expect(within(table).getAllByText(MARK).length).toBeGreaterThan(0);
    await userEvent.click(within(table).getByRole("button", { name: /My win rate/ }));
    expect(names()).toEqual(["Bob", "Ann", "Cy", "Dee"]);
  });
});

describe("low-sample win rates on the player stats page", () => {
  it("marks the player's record when it rests on too few decided plays", async () => {
    setup({
      status: 200,
      body: stats({
        filters: { year: null, game_id: null, player_id: 2, include_archived: true, group_id: null, kind: null },
        head_to_head: [ANN],
        players: [playerStat(2, "Ann", { plays: 3, wins: 1, losses: 1, draws: 1, win_rate: 0.3333 })],
      }),
    });
    renderApp("/games/players/2/stats");
    const dl = await screen.findByLabelText("Player overview");
    expect(within(dl).getByText(MARK)).toBeInTheDocument();
    expect(dl.textContent).toContain("33.3% win rate");
    // Her head-to-head with you has 8 decided plays: marked only by its own count.
    const h2h = screen.getByRole("table", { name: "Head to head" });
    expect(within(h2h).queryByText(MARK)).toBeNull();
  });
});
