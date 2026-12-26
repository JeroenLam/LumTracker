import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ANN, auth, firstCol, gameRow, gameStat, last, playerStat, setup, stats } from "@/test/gamesStatsFixtures";
import { mockApi } from "@/test/utils";
import { mockViewport, renderApp } from "@/test/utils";

// A crafted payload for `player_id=2` (Ann): 10 plays with her, 8 competitive and 2 co-op.
// Her record is 1-4-2 with one undecided play; in Azul Bob also has 3 wins, which must not leak
// into her row.
const annPayload = (over: Record<string, unknown> = {}) =>
  stats({
    filters: { year: null, game_id: null, player_id: 2, include_archived: true, group_id: null, kind: null },
    totals: {
      ...stats().totals,
      plays: 10,
      games: 2,
      players: 3,
      hours_played: 4.5,
      plays_with_duration: 3,
      my_wins: 4,
      my_losses: 2,
      my_draws: 2,
      my_undecided: 0,
      my_win_rate: 0.5,
      cooperative_plays: 2,
      cooperative_won: 1,
      cooperative_lost: 1,
    },
    head_to_head: [ANN],
    by_game: [
      gameStat(10, "Azul", {
        plays: 8,
        my_plays: 8,
        my_wins: 4,
        my_losses: 2,
        my_draws: 2,
        my_win_rate: 0.5,
        last_played_at: "2026-04-04T10:00:00Z",
        opponents: [
          { player_id: 3, name: "Bob", plays: 8, wins: 3, win_rate: 0.375 },
          { player_id: 2, name: "Ann", plays: 8, wins: 1, win_rate: 0.1667 },
        ],
      }),
      gameStat(12, "Pandemic", {
        plays: 2,
        my_plays: 2,
        cooperative_plays: 2,
        cooperative_won: 1,
        cooperative_lost: 1,
        last_played_at: "2026-04-02T10:00:00Z",
        opponents: [{ player_id: 2, name: "Ann", plays: 2, wins: 0, win_rate: null }],
      }),
    ],
    players: [
      playerStat(2, "Ann", {
        plays: 10,
        competitive_plays: 8,
        wins: 1,
        losses: 4,
        draws: 2,
        undecided: 1,
        win_rate: 0.1429,
        cooperative_plays: 2,
        cooperative_won: 1,
        cooperative_lost: 1,
        average_rank: 2.5,
        average_score: 30,
      }),
    ],
    ...over,
  });

const PLAYER_PAGE = "/games/players/2/stats";

describe("player stats page", () => {
  it("shows the player's record, per game and versus me from the payload", async () => {
    setup({ status: 200, body: annPayload() });
    renderApp(PLAYER_PAGE);
    expect(await screen.findByRole("heading", { name: "Player stats: Ann" })).toBeInTheDocument();

    const dl = screen.getByLabelText("Player overview");
    expect(within(dl).getByText("10")).toBeInTheDocument(); // plays
    expect(dl.textContent).toContain("1-4-2");
    expect(dl.textContent).toContain("14.3% win rate");
    expect(dl.textContent).toContain("4h 30m"); // hours of the plays with her
    expect(dl.textContent).toContain("2.5"); // average rank
    expect(dl.textContent).toContain("30"); // average score
    expect(dl.textContent).toContain("1 won - 1 lost"); // co-op kept apart

    // Per game: Ann's own wins (not Bob's 3 in Azul), her co-op-only game has no win rate.
    const games = screen.getByRole("table", { name: "Stats per game" });
    const azul = within(games).getByRole("button", { name: "Show stats for Azul only" }).closest("tr")!;
    expect(within(azul).getAllByRole("cell").map((c) => c.textContent)).toEqual(["8", "1", "16.7%", "4", "2", expect.any(String)]);
    const pandemic = within(games).getByRole("button", { name: "Show stats for Pandemic only" }).closest("tr")!;
    expect(within(pandemic).getAllByRole("cell").map((c) => c.textContent)).toEqual(["2", "0", "–", "0", "0", expect.any(String)]);

    // Versus me: the head-to-head row of Ann, with the record kept.
    const h2h = screen.getByRole("table", { name: "Head to head" });
    expect(firstCol(h2h).map((t) => t.replace(/^[▸▾]/, ""))).toEqual(["Ann"]);
    const row = within(h2h).getByRole("button", { name: "Ann: show games" }).closest("tr")!;
    expect(row).toHaveTextContent("4 - 1 - 2");
    expect(row).toHaveTextContent("12.5%");
  });

  it("requests the player's figures with every filter from the URL", async () => {
    const urls = setup({ status: 200, body: annPayload() });
    renderApp(`${PLAYER_PAGE}?year=2025&game=10&group=1&kind=board`);
    await screen.findByRole("heading", { name: "Player stats: Ann" });
    const q = last(urls).searchParams;
    expect(q.get("player_id")).toBe("2");
    expect([q.get("year"), q.get("game_id"), q.get("group_id"), q.get("kind")]).toEqual(["2025", "10", "1", "board"]);
    expect(q.get("include_archived")).toBe("true");
    expect(await screen.findByRole("combobox", { name: "Period" })).toHaveValue("2025");
    expect(screen.getByRole("combobox", { name: "Game" })).toHaveValue("10");
    expect(screen.getByRole("combobox", { name: "Kind" })).toHaveValue("board");
    // No opponent picker here: the player is the page.
    expect(screen.queryByRole("combobox", { name: "Opponent" })).toBeNull();
  });

  it("keeps the other filters and the player when one filter changes or clears", async () => {
    const urls = setup({ status: 200, body: annPayload() });
    const { router } = renderApp(`${PLAYER_PAGE}?year=2025&game=10&group=1&kind=board`);
    await screen.findByRole("heading", { name: "Player stats: Ann" });

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Period" }), "2026");
    expect(router.state.location.pathname).toBe(PLAYER_PAGE);
    const q = new URLSearchParams(router.state.location.search);
    expect(q.get("year")).toBe("2026");
    expect([q.get("game"), q.get("group"), q.get("kind")]).toEqual(["10", "1", "board"]);
    await waitFor(() => expect(last(urls).searchParams.get("year")).toBe("2026"));
    expect(last(urls).searchParams.get("player_id")).toBe("2");

    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(router.state.location.pathname).toBe(PLAYER_PAGE);
    expect(router.state.location.search).toBe("");
    await waitFor(() => expect(last(urls).searchParams.get("game_id")).toBeNull());
    expect(last(urls).searchParams.get("player_id")).toBe("2");
  });

  it("shows the tab bar with the player list current and the filters kept on every tab", async () => {
    setup({ status: 200, body: annPayload() });
    renderApp(`${PLAYER_PAGE}?year=2025&game=10&group=1&kind=board`);
    await screen.findByRole("heading", { name: "Player stats: Ann" });
    const tabs = screen.getByRole("navigation", { name: "Stats pages" });
    expect(within(tabs).getByRole("link", { name: "Player stats" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "My stats" })).toHaveAttribute(
      "href",
      "/games/stats?year=2025&game=10&group=1&kind=board",
    );
    expect(within(tabs).getByRole("link", { name: "Game stats" })).toHaveAttribute(
      "href",
      "/games/stats/games?year=2025&game=10&group=1&kind=board",
    );
  });

  it("says so when the player has no plays under the filters and can clear them", async () => {
    setup({
      status: 200,
      body: annPayload({
        players: [],
        head_to_head: [],
        by_game: [],
        totals: { ...annPayload().totals, plays: 0, games: 0, players: 0, my_wins: 0, my_losses: 0, my_draws: 0, cooperative_plays: 0 },
      }),
    });
    const { router } = renderApp(`${PLAYER_PAGE}?year=2020`);
    expect(await screen.findByText("Ann has no plays that match these filters.")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Clear filters" })[0]!);
    expect(router.state.location.search).toBe("");
  });

  it("explains a player with no plays at all", async () => {
    setup({
      status: 200,
      body: annPayload({
        players: [],
        head_to_head: [],
        by_game: [],
        totals: { ...annPayload().totals, plays: 0, games: 0, players: 0 },
      }),
    });
    renderApp(PLAYER_PAGE);
    expect(await screen.findByText("Ann is not in any play yet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to player stats" })).toHaveAttribute("href", "/games/stats/players");
  });

  it("shows your own record without a versus-me section", async () => {
    setup({
      status: 200,
      body: annPayload({
        players: [playerStat(1, "admin", { is_me: true, plays: 10, wins: 5, losses: 3, draws: 2, win_rate: 0.5 })],
        head_to_head: [],
      }),
    });
    renderApp("/games/players/1/stats");
    expect(await screen.findByRole("heading", { name: "Player stats: admin" })).toBeInTheDocument();
    expect(screen.getByText(/This is you/)).toBeInTheDocument();
    expect(screen.getByLabelText("Player overview").textContent).toContain("5-3-2");
    expect(screen.queryByRole("heading", { name: "Head to head versus me" })).toBeNull();
    // Your own per-game figures are your wins in each game.
    const games = screen.getByRole("table", { name: "Stats per game" });
    const azul = within(games).getByRole("button", { name: "Show stats for Azul only" }).closest("tr")!;
    expect(within(azul).getAllByRole("cell")[1]).toHaveTextContent("4");
  });

  it("sends a bad player id back to the player list", async () => {
    setup();
    const { router } = renderApp("/games/players/abc/stats");
    await screen.findByRole("heading", { name: "Player stats" });
    expect(router.state.location.pathname).toBe("/games/stats/players");
  });

  it("shows the per-game table as stacked cards on a phone", async () => {
    mockViewport({ narrow: true, touch: true });
    setup({ status: 200, body: annPayload() });
    renderApp(PLAYER_PAGE);
    const list = await screen.findByRole("list", { name: "Stats per game" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
  });

  it("shows an API error", async () => {
    setup({ status: 404, body: { error: { code: "not_found", message: "No such player" } } });
    renderApp(PLAYER_PAGE);
    expect(await screen.findByRole("alert")).toHaveTextContent("No such player");
  });
});

describe("game stats links to the player pages", () => {
  it("links each opponent in the head-to-head table to their stats, keeping the filters", async () => {
    setup();
    renderApp("/games/stats?year=2025&kind=board&group=1");
    const table = await screen.findByRole("table", { name: "Head to head" });
    expect(within(table).getByRole("link", { name: "Ann's stats" })).toHaveAttribute(
      "href",
      "/games/players/2/stats?year=2025&group=1&kind=board",
    );
  });

  it("has no filters to carry on the all-time view", async () => {
    setup();
    renderApp("/games/stats");
    const table = await screen.findByRole("table", { name: "Head to head" });
    expect(within(table).getByRole("link", { name: "Bob's stats" })).toHaveAttribute("href", "/games/players/3/stats");
  });

  it("redirects the old opponent filter to that player's stats page, keeping the other filters", async () => {
    setup();
    const { router } = renderApp("/games/stats?player=2&year=2025&game=10");
    expect(await screen.findByRole("heading", { name: "Player stats: Ann" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/games/players/2/stats");
    expect(router.state.location.search).toBe("?year=2025&game=10");
  });

  it("links the Stats button on the Players page to the player's stats", async () => {
    setup();
    renderApp("/games/players");
    const link = await screen.findByRole("link", { name: "Stats for Ann" });
    expect(link).toHaveAttribute("href", "/games/players/2/stats");
    expect(screen.getByRole("link", { name: "Stats for admin" })).toHaveAttribute("href", "/games/players/1/stats");
  });
});

describe("play lists link to the player pages", () => {
  it("links each player name in a play to their stats page", async () => {
    mockApi({
      ...auth,
      "GET /api/games/10": { status: 200, body: { ...gameRow(10, "Catan"), kind: "board" } },
      "GET /api/games/plays": {
        status: 200,
        body: {
          items: [
            {
              id: 5,
              game_id: 10,
              game_name: "Catan",
              played_at: "2026-03-01T19:30:00Z",
              duration_minutes: null,
              location: null,
              notes: null,
              cooperative: false,
              group_id: null,
              group_name: null,
              created_at: "2026-03-01T20:00:00Z",
              updated_at: "2026-03-01T20:00:00Z",
              results: [
                { player_id: 1, player_name: "admin", score: 10, rank: 1, is_winner: true, team: null },
                { player_id: 2, player_name: "Ann", score: 7, rank: 2, is_winner: false, team: null },
              ],
              winners: [{ player_id: 1, player_name: "admin" }],
            },
          ],
          total: 1,
          limit: 50,
          offset: 0,
        },
      },
    });
    renderApp("/games/10");
    const history = await screen.findByRole("list", { name: "Plays" });
    const players = within(history).getByRole("list", { name: "Players" });
    expect(within(players).getByRole("link", { name: "Ann" })).toHaveAttribute("href", "/games/players/2/stats");
    expect(within(players).getByRole("link", { name: "admin" })).toHaveAttribute("href", "/games/players/1/stats");
  });
});
