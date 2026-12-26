import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { mockViewport, renderApp } from "@/test/utils";
import { firstCol, last, months, setup, stats } from "@/test/gamesStatsFixtures";
import { formatHours, pct, streakLabel, streakWords } from "./statsFormat";

afterEach(() => vi.restoreAllMocks());

describe("format helpers", () => {
  it("formats rates, durations and streaks", () => {
    expect(pct(0.5)).toBe("50%");
    expect(pct(0.125)).toBe("12.5%");
    expect(pct(null)).toBe("–");
    expect(formatHours(3.25)).toBe("3h 15m");
    expect(formatHours(0)).toBe("0m");
    expect(streakLabel(2)).toBe("+2");
    expect(streakLabel(-3)).toBe("-3");
    expect(streakWords(1, "Ann")).toBe("you, 1 win in a row");
    expect(streakWords(-2, "Ann")).toBe("Ann, 2 wins in a row");
    expect(streakWords(0, "Ann")).toBe("no streak");
  });
});

describe("games stats page", () => {
  it("shows the overview figures", async () => {
    const urls = setup();
    renderApp("/games/stats");
    const dl = await screen.findByLabelText("Overview");
    const text = dl.textContent ?? "";
    expect(text).toContain("13"); // plays
    expect(text).toContain("3h 15m");
    expect(text).toContain("4 of 13 plays timed");
    expect(text).toContain("5-2-2");
    expect(text).toContain("55.6% win rate");
    expect(text).toContain("1 won - 1 lost");
    expect(within(dl).getByRole("button", { name: "Show stats for Azul only" })).toBeInTheDocument();
    expect(text).toContain("10 plays");
    expect(last(urls).searchParams.get("include_archived")).toBe("true");
    expect(last(urls).searchParams.get("year")).toBeNull();
    // The undecided count has an explanation.
    await userEvent.click(within(dl).getByRole("button", { name: "What are undecided plays?" }));
    expect(screen.getByRole("tooltip")).toHaveTextContent(/neither a win, a loss nor a draw/);
  });

  it("shows a dash when there is no win rate", async () => {
    setup({ status: 200, body: stats({ totals: { ...stats().totals, my_win_rate: null, my_wins: 0, my_losses: 0, my_draws: 0 } }) });
    renderApp("/games/stats");
    const dl = await screen.findByLabelText("Overview");
    expect(dl.textContent).toContain("0-0-0");
    expect(dl.textContent).toContain("No decided plays");
  });

  it("lists every opponent with the head-to-head numbers, sorted by plays", async () => {
    setup();
    renderApp("/games/stats");
    const table = await screen.findByRole("table", { name: "Head to head" });
    expect(firstCol(table).map((t) => t.replace(/^[▸▾]/, ""))).toEqual(["Ann", "Bob", "Cy", "Dee"]);
    const ann = within(table).getByRole("button", { name: "Ann: show games" }).closest("tr")!;
    const cells = within(ann).getAllByRole("cell").map((c) => c.textContent);
    expect(cells[0]).toBe("10"); // plays together
    expect(cells[1]).toContain("4 - 1 - 2"); // me - them - draws
    expect(cells[2]).toBe("50%");
    expect(cells[3]).toBe("12.5%");
    expect(within(ann).getByRole("img", { name: "You 50%, Ann 12.5%" })).toBeInTheDocument();
    expect(cells[5]).toContain("+2");
    expect(cells[5]).toContain("you, 2 wins in a row");
    expect(cells[5]).toContain("Best: you 2, Ann 1");
    expect(cells[6]).toBe("1 won - 1 lost"); // co-op kept separate
    // 'neither' is in the tooltip.
    await userEvent.click(within(ann).getByRole("button", { name: "Plays neither of you won against Ann" }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("Neither: 1 play");
    // Null rates show a dash and a "no decided plays" bar.
    const dee = within(table).getByRole("button", { name: "Dee: show games" }).closest("tr")!;
    expect(within(dee).getAllByRole("cell")[2]).toHaveTextContent("–");
    expect(within(dee).getByRole("img", { name: "No decided plays" })).toBeInTheDocument();
  });

  it("sorts the head-to-head table by my win rate, their win rate, last played and plays", async () => {
    setup();
    renderApp("/games/stats");
    const table = await screen.findByRole("table", { name: "Head to head" });
    const names = () => firstCol(table).map((t) => t.replace(/^[▸▾]/, ""));
    await userEvent.click(within(table).getByRole("button", { name: /My win rate/ }));
    expect(names()).toEqual(["Cy", "Ann", "Bob", "Dee"]); // desc, null last
    await userEvent.click(within(table).getByRole("button", { name: /My win rate/ }));
    expect(names()).toEqual(["Bob", "Ann", "Cy", "Dee"]); // asc, null still last
    await userEvent.click(within(table).getByRole("button", { name: /Their win rate/ }));
    expect(names()).toEqual(["Bob", "Ann", "Cy", "Dee"]); // 0.3333, 0.125, 0, null
    await userEvent.click(within(table).getByRole("button", { name: /Last played/ }));
    expect(names()).toEqual(["Cy", "Ann", "Bob", "Dee"]);
    expect(within(table).getByRole("columnheader", { name: /Last played/ })).toHaveAttribute("aria-sort", "descending");
    await userEvent.click(within(table).getByRole("button", { name: /Plays together/ }));
    expect(names()).toEqual(["Ann", "Bob", "Cy", "Dee"]);
  });

  it("expands a row to the per-game breakdown of that opponent", async () => {
    setup();
    renderApp("/games/stats");
    const table = await screen.findByRole("table", { name: "Head to head" });
    const toggle = within(table).getByRole("button", { name: "Ann: show games" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    expect(within(table).getByRole("button", { name: "Ann: hide games" })).toHaveAttribute("aria-expanded", "true");
    const inner = within(table).getByRole("table", { name: "Games with Ann" });
    const rows = within(inner).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Azul");
    expect(within(rows[0]!).getAllByRole("cell").map((c) => c.textContent)).toEqual(["8", "4", "1", "2"]);
    expect(rows[1]).toHaveTextContent("co-op: 1 won - 1 lost");
    await userEvent.click(within(table).getByRole("button", { name: "Ann: hide games" }));
    expect(within(table).queryByRole("table", { name: "Games with Ann" })).toBeNull();
  });

  it("lists the games, sorts them and filters by a clicked game via ?game=", async () => {
    const urls = setup();
    const { router } = renderApp("/games/stats/games");
    const table = await screen.findByRole("table", { name: "Stats per game" });
    expect(firstCol(table)).toEqual(["Azul", "Pandemic", "Brass"]);
    const azul = within(table).getByRole("button", { name: "Show stats for Azul only" }).closest("tr")!;
    const cells = within(azul).getAllByRole("cell").map((c) => c.textContent);
    expect(cells.slice(0, 6)).toEqual(["10", "9", "5", "2", "2", "55.6%"]);
    expect(cells[6]).toBe("28 / 27.5");
    expect(cells[9]).toBe("Ann (1 win)");
    await userEvent.click(within(table).getByRole("button", { name: /Last played/ }));
    expect(firstCol(table)).toEqual(["Azul", "Brass", "Pandemic"]);
    await userEvent.click(within(table).getByRole("button", { name: "Show stats for Brass only" }));
    expect(router.state.location.search).toBe("?game=11");
    await waitFor(() => expect(last(urls).searchParams.get("game_id")).toBe("11"));
    expect(await screen.findByRole("combobox", { name: "Game" })).toHaveValue("11");
  });

  it("shows the activity: plays per year, most played games and frequent opponents", async () => {
    setup();
    renderApp("/games/stats");
    expect(await screen.findByRole("img", { name: /Plays per year \(plays\)\. 2025: 1, 2026: 12/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Most played games.*Azul: 10, Pandemic: 2/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Frequent opponents.*Ann: 10, Bob: 5/ })).toBeInTheDocument();
  });

  it("charts plays per month when a year is selected", async () => {
    setup({
      status: 200,
      body: stats({
        filters: { year: 2026, game_id: null, player_id: null, include_archived: true },
        activity: { ...stats().activity, granularity: "month", periods: months },
      }),
    });
    renderApp("/games/stats?year=2026");
    expect(await screen.findByRole("img", { name: /Plays per month in 2026 \(plays\)\. Jan 2026: 2/ })).toBeInTheDocument();
  });

  it("keeps year and game in the URL and sends them to the API", async () => {
    const urls = setup();
    const { router } = renderApp("/games/stats?year=2025&game=10");
    await screen.findByRole("table", { name: "Head to head" });
    const q = last(urls).searchParams;
    expect([q.get("year"), q.get("game_id"), q.get("player_id")]).toEqual(["2025", "10", null]);
    expect(await screen.findByRole("combobox", { name: "Period" })).toHaveValue("2025");
    expect(await screen.findByRole("combobox", { name: "Game" })).toHaveValue("10");
    // The game stats page has no opponent picker any more; opponents live on the player pages.
    expect(screen.queryByRole("combobox", { name: "Opponent" })).toBeNull();

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Period" }), "2026");
    expect(router.state.location.search).toContain("year=2026");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Period" }), "");
    expect(router.state.location.search).not.toContain("year");
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(router.state.location.search).toBe("");
    await waitFor(() => expect(last(urls).searchParams.get("game_id")).toBeNull());
  });

  it("ignores a bad year in the URL", async () => {
    const urls = setup();
    renderApp("/games/stats?year=abc&game=-4");
    await screen.findByRole("table", { name: "Head to head" });
    expect(last(urls).searchParams.get("year")).toBeNull();
    expect(last(urls).searchParams.get("game_id")).toBeNull();
  });

  it("invites you to log a first play when there are no plays", async () => {
    setup({
      status: 200,
      body: stats({
        has_me: false,
        head_to_head: [],
        by_game: [],
        players: [],
        totals: { ...stats().totals, plays: 0, games: 0, players: 0, my_plays: 0, my_win_rate: null },
      }),
    });
    renderApp("/games/stats");
    expect(await screen.findByText(/No plays yet/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Log a play" })).toHaveAttribute("href", "/games/plays/new");
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("says no plays match filters and can clear them", async () => {
    setup({ status: 200, body: stats({ totals: { ...stats().totals, plays: 0 }, head_to_head: [], by_game: [] }) });
    const { router } = renderApp("/games/stats?year=2020");
    expect(await screen.findByText("No plays match these filters.")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Clear filters" })[0]!);
    expect(router.state.location.search).toBe("");
  });

  it("explains a missing 'me' player but still shows the totals", async () => {
    setup({ status: 200, body: stats({ has_me: false, head_to_head: [] }) });
    renderApp("/games/stats");
    expect(await screen.findByText(/Your own player does not exist yet/)).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Head to head" })).toBeNull();
    const dl = screen.getByLabelText("Overview");
    expect(dl.textContent).not.toContain("5-2-2");
    expect(dl.textContent).toContain("3h 15m");
  });

  it("tells when nobody else has played with you", async () => {
    setup({ status: 200, body: stats({ head_to_head: [] }) });
    renderApp("/games/stats");
    expect(await screen.findByText("You have not played with anyone else yet.")).toBeInTheDocument();
  });

  it("shows an API error", async () => {
    setup({ status: 500, body: { error: { code: "x", message: "boom" } } });
    renderApp("/games/stats");
    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("is in the navigation", async () => {
    setup();
    renderApp("/games/stats");
    await screen.findByRole("table", { name: "Head to head" });
    expect(document.querySelector('nav a[href="/games/stats"]')).not.toBeNull();
  });

  it("renders stacked cards with sorting and expansion in mobile mode", async () => {
    mockViewport({ narrow: true, touch: true });
    setup();
    renderApp("/games/stats");
    const list = await screen.findByRole("list", { name: "Head to head" });
    expect(screen.queryByRole("table", { name: "Head to head" })).toBeNull();
    const cards = within(list).getAllByRole("listitem");
    expect(cards).toHaveLength(4);
    expect(cards[0]).toHaveTextContent("Ann");
    expect(cards[0]).toHaveTextContent("4 - 1 - 2");
    expect(cards[0]).toHaveTextContent("12.5%");
    // The sort control replaces the header buttons.
    const sorts = screen.getAllByRole("combobox", { name: "Sort by" });
    await userEvent.selectOptions(sorts[0]!, "mine");
    expect(within(list).getAllByRole("listitem")[0]).toHaveTextContent("Cy");
    // Touch targets are 2.75rem.
    const toggle = within(list).getByRole("button", { name: "Cy: show games" });
    expect(toggle.className).toContain("min-h-11");
    await userEvent.click(toggle);
    expect(within(list).getByRole("table", { name: "Games with Cy" })).toBeInTheDocument();
    expect(sorts[0]!.className).toContain("min-h-11");
  });
});

describe("stats group filter", () => {
  it("keeps the group in the URL, sends it to the API and hides the groups summary while filtered", async () => {
    const urls = setup();
    const { router } = renderApp("/games/stats?group=1");
    await screen.findByRole("table", { name: "Head to head" });
    expect(last(urls).searchParams.get("group_id")).toBe("1");
    expect(await screen.findByRole("combobox", { name: "Group" })).toHaveValue("1");
    expect(screen.queryByRole("table", { name: "Stats per group" })).toBeNull();

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Group" }), "");
    expect(router.state.location.search).not.toContain("group");
    await waitFor(() => expect(last(urls).searchParams.get("group_id")).toBeNull());

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Group" }), "1");
    await waitFor(() => expect(last(urls).searchParams.get("group_id")).toBe("1"));
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(router.state.location.search).toBe("");
    await waitFor(() => expect(last(urls).searchParams.get("group_id")).toBeNull());
  });

  it("lists the groups on the all-groups view and filters by a clicked group", async () => {
    const urls = setup();
    const { router } = renderApp("/games/stats");
    const table = await screen.findByRole("table", { name: "Stats per group" });
    expect(within(table).getByText("57.1%")).toBeInTheDocument(); // Friends: 4 wins, 2 losses, 1 draw
    await userEvent.click(within(table).getByRole("button", { name: "Show stats for the group Friends only" }));
    expect(router.state.location.search).toContain("group=1");
    await waitFor(() => expect(last(urls).searchParams.get("group_id")).toBe("1"));
  });

  it("hides archived groups from the filter unless the URL selects one", async () => {
    setup();
    renderApp("/games/stats");
    const select = await screen.findByRole("combobox", { name: "Group" });
    expect(await within(select).findByRole("option", { name: "Friends" })).toBeInTheDocument();
    expect(within(select).queryByRole("option", { name: "Work (archived)" })).toBeNull();
  });

  it("shows the archived group of the URL in the filter, marked as archived", async () => {
    setup();
    renderApp("/games/stats?group=2");
    const select = await screen.findByRole("combobox", { name: "Group" });
    expect(await within(select).findByRole("option", { name: "Work (archived)" })).toBeInTheDocument();
    expect(select).toHaveValue("2");
  });
});

describe("stats kind filter", () => {
  it("keeps the kind in the URL, sends it to the API and clears with the other filters", async () => {
    const urls = setup();
    const { router } = renderApp("/games/stats?kind=web");
    await screen.findByRole("table", { name: "Head to head" });
    expect(last(urls).searchParams.get("kind")).toBe("web");
    expect(await screen.findByRole("combobox", { name: "Kind" })).toHaveValue("web");

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Kind" }), "video");
    await waitFor(() => expect(last(urls).searchParams.get("kind")).toBe("video"));
    expect(router.state.location.search).toContain("kind=video");

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Kind" }), "");
    await waitFor(() => expect(last(urls).searchParams.get("kind")).toBeNull());
    expect(router.state.location.search).not.toContain("kind");

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Kind" }), "other");
    await waitFor(() => expect(last(urls).searchParams.get("kind")).toBe("other"));
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(router.state.location.search).toBe("");
    await waitFor(() => expect(last(urls).searchParams.get("kind")).toBeNull());
  });

  it("composes the kind with the other filters in one request", async () => {
    const urls = setup();
    renderApp("/games/stats?kind=board&game=10&year=2026&group=1");
    await screen.findByRole("table", { name: "Head to head" });
    const q = last(urls).searchParams;
    expect(q.get("kind")).toBe("board");
    expect(q.get("game_id")).toBe("10");
    expect(q.get("year")).toBe("2026");
    expect(q.get("group_id")).toBe("1");
  });

  it("does not show a kind the API does not know", async () => {
    const urls = setup();
    renderApp("/games/stats?kind=film");
    await screen.findByRole("table", { name: "Head to head" });
    expect(urls.every((u) => u.searchParams.get("kind") === null)).toBe(true);
    expect(await screen.findByRole("combobox", { name: "Kind" })).toHaveValue("");
  });
});
