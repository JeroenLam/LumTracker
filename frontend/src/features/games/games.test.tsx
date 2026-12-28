import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";
import { deriveWinners, emptyForm, fromPlay, inferGroup, playGroupId, toPayload, validatePlay, type Row } from "./playForm";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

const game = (id: number, name: string, over: Record<string, unknown> = {}) => ({
  id,
  name,
  kind: "board",
  year: 2015,
  image_url: null,
  bgg_id: null,
  min_players: 2,
  max_players: 4,
  playing_time_minutes: 45,
  weight: null,
  designers: [],
  categories: [],
  source: "manual",
  notes: null,
  archived: false,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  play_count: 0,
  last_played_at: null,
  my_play_count: 0,
  my_wins: 0,
  ...over,
});

const player = (id: number, name: string, over: Record<string, unknown> = {}) => ({
  id,
  name,
  colour: null,
  archived: false,
  is_me: false,
  created_at: "2026-01-01T00:00:00Z",
  play_count: 0,
  ...over,
});

const ME = player(1, "admin", { is_me: true, play_count: 2 });
const ANNA = player(2, "Anna", { play_count: 2 });
const BOB = player(3, "Bob");

const play = (id: number, over: Record<string, unknown> = {}) => ({
  id,
  game_id: 10,
  game_name: "Catan",
  played_at: "2026-03-01T19:30:00Z",
  duration_minutes: 60,
  location: "Home",
  notes: null,
  cooperative: false,
  created_at: "2026-03-01T20:00:00Z",
  updated_at: "2026-03-01T20:00:00Z",
  results: [
    { player_id: 1, player_name: "admin", score: 10, rank: 1, is_winner: true, team: null },
    { player_id: 2, player_name: "Anna", score: 7, rank: 2, is_winner: false, team: null },
  ],
  winners: [{ player_id: 1, player_name: "admin" }],
  ...over,
});

const page = <T,>(items: T[]) => ({ status: 200, body: { items, total: items.length, limit: 50, offset: 0 } });
const players = (items: unknown[]) => ({ status: 200, body: { items } });
const err = (status: number, message: string): Mocked => ({ status, body: { error: { code: "x", message } } });

const CATAN = game(10, "Catan", { play_count: 2, my_play_count: 2, my_wins: 1, last_played_at: "2026-03-01T19:30:00Z" });

/** Record the URLs a route was asked with. */
function recorder(body: Mocked) {
  const urls: URL[] = [];
  return { urls, handler: (req: Request) => (urls.push(new URL(req.url)), body) };
}

const lastUrl = (urls: URL[]) => urls[urls.length - 1]!;
const body = (calls: { key: string; body: unknown }[], key: string) => calls.filter((c) => c.key === key).at(-1)?.body;

afterEach(() => vi.restoreAllMocks());

describe("games library", () => {
  it("lists games with plays, last played and my wins, and searches and sorts via the API", async () => {
    const list = recorder(page([CATAN, game(11, "Azul", { bgg_id: 230802, source: "bgg" })]));
    mockApi({ ...auth, "GET /api/games": list.handler });
    renderApp("/games/library");
    const grid = await screen.findByRole("list", { name: "Games" });
    const card = within(grid).getAllByRole("listitem")[0]!;
    expect(within(card).getByRole("link", { name: "Catan" })).toHaveAttribute("href", "/games/10");
    expect(card).toHaveTextContent("2 plays");
    expect(card).toHaveTextContent("My wins: 1");
    expect(card).toHaveTextContent("2-4 players");
    // A BGG game is shown: the credit is required.
    expect(screen.getByRole("link", { name: "Powered by BoardGameGeek" })).toHaveAttribute("href", "https://boardgamegeek.com");

    await userEvent.type(screen.getByRole("searchbox", { name: "Search games" }), "cat");
    await waitFor(() => expect(lastUrl(list.urls).searchParams.get("q")).toBe("cat"));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Sort games" }), "plays");
    await waitFor(() => expect(lastUrl(list.urls).searchParams.get("sort")).toBe("plays"));
    expect(lastUrl(list.urls).searchParams.get("archived")).toBe("exclude");
    await userEvent.click(screen.getByRole("checkbox", { name: "Show archived" }));
    await waitFor(() => expect(lastUrl(list.urls).searchParams.get("archived")).toBe("include"));
  });

  it("paginates", async () => {
    const list = recorder({ status: 200, body: { items: [CATAN], total: 50, limit: 24, offset: 0 } });
    mockApi({ ...auth, "GET /api/games": list.handler });
    renderApp("/games/library");
    await screen.findByRole("list", { name: "Games" });
    expect(screen.getByText("Page 1 of 3")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(lastUrl(list.urls).searchParams.get("offset")).toBe("24"));
  });

  it("shows an empty state", async () => {
    mockApi({ ...auth, "GET /api/games": page([]) });
    renderApp("/games/library");
    expect(await screen.findByText(/No games yet/)).toBeInTheDocument();
  });
});

describe("add a game", () => {
  const hits = {
    status: 200,
    body: {
      items: [
        { bgg_id: 13, name: "Catan", year: 1995, is_expansion: false, already_added: true, game_id: 10 },
        { bgg_id: 14, name: "Catan: Seafarers", year: 1997, is_expansion: true, already_added: false, game_id: null },
      ],
    },
  };

  it("adds from a BoardGameGeek search, shows already added and expansions and the credit", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/games": page([]),
      "GET /api/games/search-bgg": hits,
      "POST /api/games/from-bgg": { status: 201, body: game(20, "Catan: Seafarers", { bgg_id: 14, source: "bgg" }) },
      "GET /api/games/20": { status: 200, body: game(20, "Catan: Seafarers", { bgg_id: 14, source: "bgg" }) },
      "GET /api/games/plays": page([]),
    });
    const { router } = renderApp("/games/library");
    await userEvent.click(await screen.findByRole("button", { name: "Add game" }));
    // The credit is there before any search too.
    expect(screen.getByRole("link", { name: "Powered by BoardGameGeek" })).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: "Search BoardGameGeek" }), "catan");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    const results = await screen.findByRole("list", { name: "BoardGameGeek results" });
    expect(within(results).getByText("Already added")).toBeInTheDocument();
    expect(within(results).queryByRole("button", { name: "Add Catan" })).toBeNull();
    expect(within(results).getByText("Expansion")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Powered by BoardGameGeek" }).length).toBeGreaterThan(0);
    await userEvent.click(within(results).getByRole("button", { name: "Add Catan: Seafarers" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/games/20"));
    expect(body(api.calls, "POST /api/games/from-bgg")).toEqual({ bgg_id: 14 });
  });

  it("falls back to the manual form when BoardGameGeek answers 503", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/games": page([]),
      "GET /api/games/search-bgg": err(503, "BoardGameGeek requires an access token. You can still add games manually."),
      "POST /api/games": { status: 201, body: game(21, "Root") },
      "GET /api/games/21": { status: 200, body: game(21, "Root") },
      "GET /api/games/plays": page([]),
    });
    const { router } = renderApp("/games/library");
    await userEvent.click(await screen.findByRole("button", { name: "Add game" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Search BoardGameGeek" }), "root");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("requires an access token");
    await userEvent.click(within(alert).getByRole("button", { name: "Add the game manually" }));
    await userEvent.type(screen.getByLabelText("Name"), "Root");
    await userEvent.type(screen.getByLabelText("Year"), "2018");
    await userEvent.type(screen.getByLabelText("Min players"), "2");
    await userEvent.type(screen.getByLabelText("Max players"), "4");
    await userEvent.type(screen.getByLabelText("Playing time (min)"), "90");
    await userEvent.type(screen.getByLabelText("Notes"), "Woodland");
    await userEvent.click(screen.getByRole("button", { name: "Create game" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/games/21"));
    expect(body(api.calls, "POST /api/games")).toEqual({
      name: "Root",
      kind: "board",
      year: 2018,
      min_players: 2,
      max_players: 4,
      playing_time_minutes: 90,
      image_url: null,
      notes: "Woodland",
    });
  });

  const steamHits = {
    status: 200,
    body: {
      items: [
        { app_id: 620, name: "Portal 2", already_added: false, game_id: null },
        { app_id: 570, name: "Dota 2", already_added: true, game_id: 10 },
      ],
    },
  };

  it("adds from a Steam search, shows already added and the Steam credit", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/games": page([]),
      "GET /api/games/search-steam": steamHits,
      "POST /api/games/from-steam": {
        status: 201,
        body: game(22, "Portal 2", { kind: "video", source: "steam", steam_app_id: 620 }),
      },
      "GET /api/games/22": { status: 200, body: game(22, "Portal 2", { kind: "video", source: "steam", steam_app_id: 620 }) },
      "GET /api/games/plays": page([]),
    });
    const { router } = renderApp("/games/library");
    await userEvent.click(await screen.findByRole("button", { name: "Add game" }));
    await userEvent.click(screen.getByRole("tab", { name: "Search Steam" }));
    expect(screen.getByRole("link", { name: "Steam store" })).toHaveAttribute("href", "https://store.steampowered.com");
    await userEvent.type(screen.getByRole("textbox", { name: "Search Steam" }), "portal");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    const results = await screen.findByRole("list", { name: "Steam results" });
    expect(within(results).getByText("Already added")).toBeInTheDocument();
    expect(within(results).queryByRole("button", { name: "Add Dota 2" })).toBeNull();
    await userEvent.click(within(results).getByRole("button", { name: "Add Portal 2" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/games/22"));
    expect(body(api.calls, "POST /api/games/from-steam")).toEqual({ app_id: 620 });
  });

  it("says why Steam is off and offers the manual form", async () => {
    mockApi({
      ...auth,
      "GET /api/games": page([]),
      "GET /api/games/search-steam": err(503, "Steam is turned off for you under Settings > Sources. Adding games manually still works"),
    });
    renderApp("/games/library");
    await userEvent.click(await screen.findByRole("button", { name: "Add game" }));
    await userEvent.click(screen.getByRole("tab", { name: "Search Steam" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Search Steam" }), "portal");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("turned off for you");
    await userEvent.click(within(alert).getByRole("button", { name: "Add the game manually" }));
    expect(screen.getByLabelText("Name")).toBeInTheDocument();
  });

  it("checks the manual form before sending", async () => {
    mockApi({ ...auth, "GET /api/games": page([]) });
    renderApp("/games/library");
    await userEvent.click(await screen.findByRole("button", { name: "Add game" }));
    await userEvent.click(screen.getByRole("tab", { name: "Add manually" }));
    await userEvent.type(screen.getByLabelText("Name"), "X");
    await userEvent.type(screen.getByLabelText("Min players"), "5");
    await userEvent.type(screen.getByLabelText("Max players"), "2");
    await userEvent.click(screen.getByRole("button", { name: "Create game" }));
    expect(await screen.findByText(/minimum number of players/)).toBeInTheDocument();
  });
});

describe("game page", () => {
  const plays = page([play(5)]);

  it("shows details, the BGG link and credit, the history with winners and explains the delete rule", async () => {
    mockApi({
      ...auth,
      "GET /api/games/10": { status: 200, body: { ...CATAN, bgg_id: 13, source: "bgg" } },
      "GET /api/games/plays": plays,
    });
    renderApp("/games/10");
    expect(await screen.findByRole("heading", { name: "Catan" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View on BoardGameGeek" })).toHaveAttribute("href", "https://boardgamegeek.com/boardgame/13");
    expect(screen.getByRole("link", { name: "Powered by BoardGameGeek" })).toBeInTheDocument();
    const history = await screen.findByRole("list", { name: "Plays" });
    expect(within(history).getByText("Won by admin")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Log a play" })).toHaveAttribute("href", "/games/plays/new?game=10");
    expect(screen.getByRole("button", { name: "Delete game" })).toBeDisabled();
    expect(screen.getByText(/cannot be deleted/)).toBeInTheDocument();
  });

  it("links a Steam game to its store page, credits Steam and refreshes it from Steam", async () => {
    const steamGame = game(10, "Portal 2", { kind: "video", source: "steam", steam_app_id: 620 });
    const api = mockApi({
      ...auth,
      "GET /api/games/10": { status: 200, body: steamGame },
      "GET /api/games/plays": plays,
      "POST /api/games/10/refresh-steam": { status: 200, body: { ...steamGame, name: "Portal 2 (updated)" } },
    });
    renderApp("/games/10");
    expect(await screen.findByRole("heading", { name: "Portal 2" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View on Steam" })).toHaveAttribute("href", "https://store.steampowered.com/app/620/");
    expect(screen.getByRole("link", { name: "Steam store" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Powered by BoardGameGeek" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Refresh from Steam" }));
    await waitFor(() => expect(api.calls.some((c) => c.key === "POST /api/games/10/refresh-steam")).toBe(true));
  });

  it("archives, and deletes a game without plays after confirming", async () => {
    const fresh = game(12, "Fresh");
    const api = mockApi({
      ...auth,
      "GET /api/games/12": { status: 200, body: fresh },
      "GET /api/games/plays": page([]),
      "POST /api/games/12/archive": { status: 200, body: { ...fresh, archived: true } },
      "DELETE /api/games/12": { status: 204 },
      "GET /api/games": page([]),
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const { router } = renderApp("/games/12");
    await userEvent.click(await screen.findByRole("button", { name: "Archive" }));
    await waitFor(() => expect(api.calls.some((c) => c.key === "POST /api/games/12/archive")).toBe(true));
    expect(screen.queryByRole("link", { name: "Powered by BoardGameGeek" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Delete game" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/games/library"));
  });

  it("edits the game", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/games/12": { status: 200, body: game(12, "Fresh") },
      "GET /api/games/plays": page([]),
      "PATCH /api/games/12": { status: 200, body: game(12, "Fresher") },
    });
    renderApp("/games/12");
    await userEvent.click(await screen.findByRole("button", { name: "Edit game" }));
    const name = screen.getByLabelText("Name");
    await userEvent.clear(name);
    await userEvent.type(name, "Fresher");
    await userEvent.click(screen.getByRole("button", { name: "Save game" }));
    await waitFor(() => expect(body(api.calls, "PATCH /api/games/12")).toMatchObject({ name: "Fresher" }));
  });
});

describe("log a play", () => {
  function setup(extra: Record<string, Mocked | ((r: Request) => Mocked)> = {}) {
    return mockApi({
      ...auth,
      "GET /api/games": page([CATAN, game(11, "Azul")]),
      "GET /api/games/10": { status: 200, body: CATAN },
      "GET /api/games/players": players([ME, ANNA, BOB]),
      "POST /api/games/plays": { status: 201, body: play(9) },
      "GET /api/games/plays": page([]),
      ...extra,
    });
  }

  it("starts with me, preselects the game from a game page and records a marked winner", async () => {
    const api = setup();
    const { router } = renderApp("/games/plays/new?game=10");
    const rows = await screen.findByRole("list", { name: "Players in this play" });
    expect(within(rows).getAllByRole("listitem")).toHaveLength(1);
    expect(within(rows).getByText("admin")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Game" })).toHaveValue("10"));
    await userEvent.click(screen.getByRole("button", { name: "Add Anna" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Anna is a winner" }));
    await userEvent.type(screen.getByLabelText("Duration (minutes)"), "75");
    await userEvent.type(screen.getByLabelText("Location"), "Cafe");
    expect(screen.getByText("Winner: Anna (marked)")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/games/10"));
    const sent = body(api.calls, "POST /api/games/plays") as Record<string, unknown>;
    expect(sent).toMatchObject({ game_id: 10, duration_minutes: 75, location: "Cafe", cooperative: false });
    expect(sent.results).toEqual([
      { player_id: 1, score: null, rank: null, is_winner: false },
      { player_id: 2, score: null, rank: null, is_winner: true },
    ]);
    expect(typeof sent.played_at).toBe("string");
  });

  it("leaves the winner to the server when only scores are given", async () => {
    const api = setup();
    renderApp("/games/plays/new?game=10");
    await screen.findByRole("list", { name: "Players in this play" });
    await userEvent.click(screen.getByRole("button", { name: "Add Anna" }));
    await userEvent.type(screen.getByLabelText("Score of admin"), "8");
    await userEvent.type(screen.getByLabelText("Score of Anna"), "11");
    expect(screen.getByText("Winner: Anna (highest score)")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    await waitFor(() => expect(api.calls.some((c) => c.key === "POST /api/games/plays")).toBe(true));
    const results = (body(api.calls, "POST /api/games/plays") as { results: Record<string, unknown>[] }).results;
    expect(results.map((r) => [r.player_id, r.score, r.is_winner])).toEqual([
      [1, 8, null],
      [2, 11, null],
    ]);
  });

  it("records a cooperative play with one shared outcome and no ranks", async () => {
    const api = setup();
    renderApp("/games/plays/new?game=10");
    await screen.findByRole("list", { name: "Players in this play" });
    await userEvent.click(screen.getByRole("button", { name: "Add Bob" }));
    await userEvent.click(screen.getByRole("checkbox", { name: /Cooperative/ }));
    expect(screen.queryByLabelText("Rank of Bob")).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Bob is a winner" })).toBeNull();
    await userEvent.click(screen.getByRole("radio", { name: "Lost" }));
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    await waitFor(() => expect(api.calls.some((c) => c.key === "POST /api/games/plays")).toBe(true));
    const sent = body(api.calls, "POST /api/games/plays") as { cooperative: boolean; results: Record<string, unknown>[] };
    expect(sent.cooperative).toBe(true);
    expect(sent.results.map((r) => [r.rank, r.is_winner])).toEqual([
      [null, false],
      [null, false],
    ]);
  });

  it("creates a player inline and adds it to the play", async () => {
    const api = setup({ "POST /api/games/players": { status: 201, body: player(4, "Cleo") } });
    renderApp("/games/plays/new?game=10");
    await screen.findByRole("list", { name: "Players in this play" });
    await userEvent.type(screen.getByLabelText("New player name"), "Cleo");
    await userEvent.click(screen.getByRole("button", { name: "Create player" }));
    const rows = screen.getByRole("list", { name: "Players in this play" });
    expect(await within(rows).findByText("Cleo")).toBeInTheDocument();
    expect(body(api.calls, "POST /api/games/players")).toEqual({ name: "Cleo" });
  });

  it("explains what is missing without calling the server", async () => {
    const api = setup();
    renderApp("/games/plays/new");
    const rows = await screen.findByRole("list", { name: "Players in this play" });
    await userEvent.click(within(rows).getByRole("button", { name: "Remove admin" }));
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Choose a game.");
    expect(alert).toHaveTextContent("A play needs at least one player.");
    expect(api.calls.some((c) => c.key === "POST /api/games/plays")).toBe(false);
  });

  it("flags a bad rank and shows the server's 422 message", async () => {
    setup({ "POST /api/games/plays": err(422, "all players of a cooperative play share one outcome") });
    renderApp("/games/plays/new?game=10");
    await screen.findByRole("list", { name: "Players in this play" });
    await userEvent.type(screen.getByLabelText("Rank of admin"), "0");
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    expect(await screen.findByText("The rank of admin must be 1 or higher.")).toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("Rank of admin"));
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    expect(await screen.findByText(/share one outcome/)).toBeInTheDocument();
  });

  it("edits a play, then deletes another after confirming", async () => {
    const api = setup({
      "GET /api/games/plays/5": { status: 200, body: play(5) },
      "PATCH /api/games/plays/5": { status: 200, body: play(5) },
      "DELETE /api/games/plays/5": { status: 204 },
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const { router } = renderApp("/games/plays/5/edit");
    await screen.findByRole("list", { name: "Players in this play" });
    // Ranks decide this play's winner, so the stored winner is not pinned as a manual mark.
    expect(screen.getByRole("checkbox", { name: "admin is a winner" })).not.toBeChecked();
    expect(screen.getByLabelText("Score of Anna")).toHaveValue("7");
    await userEvent.clear(screen.getByLabelText("Location"));
    await userEvent.type(screen.getByLabelText("Location"), "Park");
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/games/10"));
    expect(body(api.calls, "PATCH /api/games/plays/5")).toMatchObject({ location: "Park", game_id: 10 });

    await router.navigate("/games/plays/5/edit");
    // Wait for the form to settle (its loading guard can swap it once more after a save).
    await screen.findByRole("list", { name: "Players in this play" });
    // The form can re-render right after navigation, which detaches a button found a moment earlier and
    // silently drops the click on a slow machine, so click again until the delete is actually sent.
    await waitFor(
      async () => {
        if (!api.calls.some((c) => c.key === "DELETE /api/games/plays/5")) {
          await userEvent.click(await screen.findByRole("button", { name: "Delete play" }));
        }
        expect(api.calls.some((c) => c.key === "DELETE /api/games/plays/5")).toBe(true);
      },
      { timeout: 5000 },
    );
  });
});

describe("players page", () => {
  it("lists me first with counts, and protects me from archive, merge and delete", async () => {
    mockApi({ ...auth, "GET /api/games/players": players([ME, ANNA, BOB]) });
    renderApp("/games/players");
    const list = await screen.findByRole("list", { name: "Players" });
    const items = within(list).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("admin");
    expect(items[0]).toHaveTextContent("Me");
    expect(items[0]).toHaveTextContent("2 plays");
    expect(within(items[0]!).queryByRole("button", { name: /Archive|Merge|Delete/ })).toBeNull();
    expect(within(items[0]!).getByText(/cannot be archived, merged away or deleted/)).toBeInTheDocument();
    // Anna has plays: delete is off. Bob has none: delete is on.
    expect(within(items[1]!).getByRole("button", { name: "Delete Anna" })).toBeDisabled();
    expect(within(items[2]!).getByRole("button", { name: "Delete Bob" })).toBeEnabled();
  });

  it("adds, renames, archives and deletes a player", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/games/players": players([ME, ANNA, BOB]),
      "POST /api/games/players": { status: 201, body: player(4, "Cleo") },
      "PATCH /api/games/players/3": { status: 200, body: BOB },
      "DELETE /api/games/players/3": { status: 204 },
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderApp("/games/players");
    await screen.findByRole("list", { name: "Players" });
    await userEvent.type(screen.getByLabelText("New player name"), "Cleo");
    await userEvent.click(screen.getByRole("button", { name: "Add player" }));
    await waitFor(() => expect(body(api.calls, "POST /api/games/players")).toEqual({ name: "Cleo" }));
    await userEvent.click(screen.getByRole("button", { name: "Rename Bob" }));
    const input = screen.getByLabelText("New name for Bob");
    await userEvent.clear(input);
    await userEvent.type(input, "Robert");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(body(api.calls, "PATCH /api/games/players/3")).toEqual({ name: "Robert" }));
    await userEvent.click(screen.getByRole("button", { name: "Archive Bob" }));
    await waitFor(() => expect(body(api.calls, "PATCH /api/games/players/3")).toEqual({ archived: true }));
    await userEvent.click(screen.getByRole("button", { name: "Delete Bob" }));
    await waitFor(() => expect(api.calls.some((c) => c.key === "DELETE /api/games/players/3")).toBe(true));
  });

  it("shows the server's message for a duplicate name", async () => {
    mockApi({
      ...auth,
      "GET /api/games/players": players([ME]),
      "POST /api/games/players": err(409, "a player named 'admin' already exists"),
    });
    renderApp("/games/players");
    await userEvent.type(await screen.findByLabelText("New player name"), "admin");
    await userEvent.click(screen.getByRole("button", { name: "Add player" }));
    expect(await screen.findByText(/already exists/)).toBeInTheDocument();
  });

  it("merges a player into another, me included as a target", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/games/players": players([ME, ANNA, BOB]),
      "POST /api/games/players/3/merge": {
        status: 200,
        body: { player: ANNA, moved_results: 1, combined_results: 0 },
      },
    });
    renderApp("/games/players");
    await userEvent.click(await screen.findByRole("button", { name: "Merge Bob" }));
    const dialog = screen.getByRole("dialog", { name: "Merge Bob" });
    const options = within(dialog).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["Choose a player", "admin (me)", "Anna"]);
    expect(within(dialog).getByRole("button", { name: "Merge players" })).toBeDisabled();
    await userEvent.selectOptions(within(dialog).getByRole("combobox"), "Anna");
    await userEvent.click(within(dialog).getByRole("button", { name: "Merge players" }));
    await waitFor(() => expect(body(api.calls, "POST /api/games/players/3/merge")).toEqual({ into_id: 2 }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});

describe("games home", () => {
  it("shows counts, a log button and recent plays with winners", async () => {
    mockApi({
      ...auth,
      "GET /api/games": { status: 200, body: { items: [CATAN], total: 7, limit: 1, offset: 0 } },
      "GET /api/games/players": players([ME, ANNA]),
      "GET /api/games/plays": page([play(5), play(6, { cooperative: true, winners: [], results: [{ player_id: 1, player_name: "admin", score: null, rank: null, is_winner: false, team: null }] })]),
    });
    renderApp("/games/home");
    const recent = await screen.findByRole("list", { name: "Recent plays" });
    expect(within(recent).getByText("Won by admin")).toBeInTheDocument();
    expect(within(recent).getByText("Lost together")).toBeInTheDocument();
    expect(screen.getByLabelText("Counts")).toHaveTextContent("7");
    expect(screen.getByRole("link", { name: "Log a play" })).toHaveAttribute("href", "/games/plays/new");
  });
});

describe("play form rules", () => {
  const row = (playerId: number, over: Partial<Row> = {}): Row => ({ playerId, name: `P${playerId}`, score: "", rank: "", winner: false, ...over });
  const form = (rows: Row[], over = {}) => ({ ...emptyForm(), gameId: 1, rows, ...over });

  it("derives winners like the server: marks, then rank, then score, else nobody", () => {
    expect(deriveWinners([row(1, { winner: true, rank: "2" }), row(2, { rank: "1" })])).toEqual({ ids: [1], basis: "marked" });
    expect(deriveWinners([row(1, { rank: "1" }), row(2, { rank: "1" }), row(3, { rank: "2" })])).toEqual({ ids: [1, 2], basis: "rank" });
    expect(deriveWinners([row(1, { score: "5" }), row(2, { score: "9" })])).toEqual({ ids: [2], basis: "score" });
    expect(deriveWinners([row(1), row(2)])).toEqual({ ids: [], basis: "none" });
  });

  it("validates", () => {
    expect(validatePlay(form([]))).toContain("A play needs at least one player.");
    expect(validatePlay({ ...form([row(1)]), gameId: null })).toContain("Choose a game.");
    expect(validatePlay(form([row(1), row(1)]))).toContain("A player can only appear once in a play.");
    expect(validatePlay(form([row(1, { rank: "1.5" })]))).toContain("The rank of P1 must be 1 or higher.");
    expect(validatePlay(form([row(1, { score: "abc" })]))).toContain("The score of P1 must be a number.");
    expect(validatePlay(form([row(1, { rank: "0" })], { cooperative: true }))).toEqual([]);
    expect(validatePlay(form([row(1)]))).toEqual([]);
  });

  it("builds the payload and round-trips a stored play", () => {
    const f = form([row(1, { winner: true }), row(2)], { cooperative: false });
    expect(toPayload(f).results.map((r) => r.is_winner)).toEqual([true, false]);
    const coop = toPayload({ ...f, cooperative: true, won: false, rows: [row(1, { rank: "3" })] });
    expect(coop.results).toEqual([{ player_id: 1, score: null, rank: null, is_winner: false }]);
    const stored = fromPlay(play(1) as never);
    expect(stored.rows.every((r) => !r.winner)).toBe(true);
    const marked = fromPlay(play(1, { results: [
      { player_id: 1, player_name: "admin", score: null, rank: null, is_winner: true, team: null },
      { player_id: 2, player_name: "Anna", score: null, rank: null, is_winner: false, team: null },
    ] }) as never);
    expect(marked.rows.map((r) => r.winner)).toEqual([true, false]);
  });
});

// --- play groups (issue #90) -----------------------------------------------------------------

const group = (id: number, name: string, over: Record<string, unknown> = {}) => ({
  id,
  name,
  colour: null,
  archived: false,
  created_at: "2026-01-01T00:00:00Z",
  play_count: 0,
  ...over,
});
const FRIENDS = group(1, "Friends", { colour: "#336699", play_count: 2 });
const WORK = group(2, "Work");
const OLD_WORK = group(3, "Old work", { archived: true });

/** The group list honours `?archived=`, so archived groups only show when asked for. */
function groupList(items: () => unknown[]) {
  return (req: Request) => {
    const archived = new URL(req.url).searchParams.get("archived") ?? "exclude";
    const shown = (items() as { archived: boolean }[]).filter((g) =>
      archived === "include" ? true : archived === "only" ? g.archived : !g.archived,
    );
    return { status: 200, body: { items: shown } };
  };
}

describe("play groups on the players page", () => {
  it("creates, renames, recolours, archives and deletes a group, after confirming the delete", async () => {
    const groups = [FRIENDS, WORK];
    const api = mockApi({
      ...auth,
      "GET /api/games/players": players([ME, ANNA, BOB]),
      "GET /api/games/groups": groupList(() => groups),
      "POST /api/games/groups": { status: 201, body: group(4, "Book club") },
      "PATCH /api/games/groups/1": { status: 200, body: FRIENDS },
      "PATCH /api/games/groups/2": { status: 200, body: WORK },
      "DELETE /api/games/groups/2": { status: 204 },
    });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderApp("/games/players");
    const list = await screen.findByRole("list", { name: "Groups" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    expect(within(list).getByText("2 plays")).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("New group name"), "Book club");
    await userEvent.click(screen.getByRole("button", { name: "Add group" }));
    await waitFor(() => expect(body(api.calls, "POST /api/games/groups")).toEqual({ name: "Book club", colour: null }));

    await userEvent.click(screen.getByRole("button", { name: "Rename the group Friends" }));
    const name = screen.getByLabelText("New name for the group Friends");
    await userEvent.clear(name);
    await userEvent.type(name, "Old friends");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(body(api.calls, "PATCH /api/games/groups/1")).toEqual({ name: "Old friends" }));

    fireEvent.change(screen.getByLabelText("Colour of the group Friends"), { target: { value: "#ff0000" } });
    await waitFor(() => expect(body(api.calls, "PATCH /api/games/groups/1")).toEqual({ colour: "#ff0000" }));

    await userEvent.click(screen.getByRole("button", { name: "Archive the group Work" }));
    await waitFor(() => expect(body(api.calls, "PATCH /api/games/groups/2")).toEqual({ archived: true }));

    // Declining the confirmation deletes nothing; the message says the plays are kept.
    await userEvent.click(screen.getByRole("button", { name: "Delete the group Work" }));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("Its plays are kept and become untagged"));
    expect(api.calls.some((c) => c.key === "DELETE /api/games/groups/2")).toBe(false);

    confirm.mockReturnValue(true);
    await userEvent.click(screen.getByRole("button", { name: "Delete the group Work" }));
    await waitFor(() => expect(api.calls.some((c) => c.key === "DELETE /api/games/groups/2")).toBe(true));
  });

  it("hides archived groups until asked and shows the server's message for a duplicate name", async () => {
    mockApi({
      ...auth,
      "GET /api/games/players": players([ME]),
      "GET /api/games/groups": groupList(() => [FRIENDS, OLD_WORK]),
      "POST /api/games/groups": err(409, "a group named 'friends' already exists"),
    });
    renderApp("/games/players");
    const list = await screen.findByRole("list", { name: "Groups" });
    expect(within(list).queryByText(/Old work/)).toBeNull();
    await userEvent.click(screen.getByRole("checkbox", { name: "Show archived groups" }));
    expect(await within(list).findByText(/Old work/)).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("New group name"), "friends");
    await userEvent.click(screen.getByRole("button", { name: "Add group" }));
    expect(await screen.findByText("a group named 'friends' already exists")).toBeInTheDocument();
  });
});

describe("play form group select", () => {
  const base = {
    ...auth,
    "GET /api/games": page([CATAN]),
    "GET /api/games/10": { status: 200, body: CATAN },
    "GET /api/games/players": players([ME, ANNA]),
    "GET /api/games/plays": page([]),
  };

  beforeEach(() => window.localStorage.clear());

  it("defaults to no group, saves the chosen group and remembers it for the next play", async () => {
    const api = mockApi({
      ...base,
      "GET /api/games/groups": { status: 200, body: { items: [FRIENDS, WORK] } },
      "POST /api/games/plays": { status: 201, body: play(9, { group_id: 1, group_name: "Friends" }) },
    });
    const { router } = renderApp("/games/plays/new?game=10");
    const select = await screen.findByRole("combobox", { name: "Group" });
    expect(select).toHaveValue("");
    await userEvent.selectOptions(select, "Friends");
    await userEvent.click(await screen.findByRole("button", { name: "Add Anna" }));
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/games/10"));
    expect(body(api.calls, "POST /api/games/plays")).toMatchObject({ game_id: 10, group_id: 1 });
    expect(window.localStorage.getItem("lumtracker.games.lastGroup")).toBe("1");
  });

  it("starts in the group of the last play, unless that group is archived", async () => {
    mockApi({ ...base, "GET /api/games/groups": { status: 200, body: { items: [FRIENDS, OLD_WORK] } } });
    window.localStorage.setItem("lumtracker.games.lastGroup", "1");
    const first = renderApp("/games/plays/new?game=10");
    expect(await screen.findByRole("combobox", { name: "Group" })).toHaveValue("1");
    first.unmount();

    // The archived group is not offered, so the play starts with no group.
    window.localStorage.setItem("lumtracker.games.lastGroup", "3");
    renderApp("/games/plays/new?game=10");
    const select = await screen.findByRole("combobox", { name: "Group" });
    expect(select).toHaveValue("");
    expect(within(select).queryByRole("option", { name: "Old work (archived)" })).toBeNull();
  });

  it("shows an archived group on a play that is in it, and can move the play out of it", async () => {
    const api = mockApi({
      ...base,
      "GET /api/games/groups": { status: 200, body: { items: [FRIENDS, OLD_WORK] } },
      "GET /api/games/plays/9": { status: 200, body: play(9, { group_id: 3, group_name: "Old work" }) },
      "PATCH /api/games/plays/9": { status: 200, body: play(9) },
    });
    renderApp("/games/plays/9/edit");
    const select = await screen.findByRole("combobox", { name: "Group" });
    expect(select).toHaveValue("3");
    expect(within(select).getByRole("option", { name: "Old work (archived)" })).toBeInTheDocument();
    await userEvent.selectOptions(select, "");
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    await waitFor(() => expect(body(api.calls, "PATCH /api/games/plays/9")).toMatchObject({ group_id: null }));
  });
});

describe("play history shows the group", () => {
  it("shows the play's group on each play of the game page", async () => {
    mockApi({
      ...auth,
      "GET /api/games/10": { status: 200, body: CATAN },
      "GET /api/games/plays": page([play(5, { group_id: 1, group_name: "Friends" }), play(6)]),
    });
    renderApp("/games/10");
    const history = await screen.findByRole("list", { name: "Plays" });
    const items = within(history).getAllByRole("listitem");
    expect(within(items[0]!).getByText("Friends")).toBeInTheDocument();
    expect(within(items[1]!).queryByText("Friends")).toBeNull();
  });
});

describe("game kinds", () => {
  const VIDEO = game(20, "Doom", { kind: "video", play_count: 1 });
  const WEB = game(21, "GeoGuessr", { kind: "web" });

  it("offers the four kinds in the manual form, board by default, and sends the chosen one", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/games": page([]),
      "POST /api/games": { status: 201, body: game(22, "Doom", { kind: "video" }) },
      "GET /api/games/22": { status: 200, body: game(22, "Doom", { kind: "video" }) },
      "GET /api/games/22/plays": page([]),
    });
    renderApp("/games/library");
    await userEvent.click(await screen.findByRole("button", { name: "Add game" }));
    await userEvent.click(screen.getByRole("tab", { name: "Add manually" }));
    const kind = within(screen.getByRole("tabpanel", { name: "Add manually" })).getByLabelText("Kind");
    expect(kind).toHaveValue("board");
    expect(within(kind).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Board game",
      "Computer game",
      "Web game",
      "Other",
    ]);
    await userEvent.type(screen.getByLabelText("Name"), "Doom");
    await userEvent.selectOptions(kind, "Computer game");
    await userEvent.click(screen.getByRole("button", { name: "Create game" }));
    await waitFor(() => expect(body(api.calls, "POST /api/games")).toMatchObject({ name: "Doom", kind: "video" }));
  });

  it("shows a kind badge on each card and filters the library by kind through the URL", async () => {
    const list = recorder(page([VIDEO, WEB]));
    mockApi({ ...auth, "GET /api/games": list.handler });
    renderApp("/games/library");
    const grid = await screen.findByRole("list", { name: "Games" });
    const [doom, geo] = within(grid).getAllByRole("listitem");
    expect(within(doom!).getByText("Computer game")).toBeInTheDocument();
    expect(within(geo!).getByText("Web game")).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Filter by kind" }), "web");
    await waitFor(() => expect(lastUrl(list.urls).searchParams.get("kind")).toBe("web"));
    expect(screen.getByRole("combobox", { name: "Filter by kind" })).toHaveValue("web");
  });

  it("says which kind has no games", async () => {
    mockApi({ ...auth, "GET /api/games": page([]) });
    renderApp("/games/library?kind=other");
    expect(await screen.findByText(/No games found of kind Other/)).toBeInTheDocument();
  });

  it("shows the kind on the game page and edits it, sending only the kind change", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/games/21": { status: 200, body: WEB },
      "GET /api/games/plays": page([]),
      "PATCH /api/games/21": { status: 200, body: { ...WEB, kind: "other" } },
    });
    renderApp("/games/21");
    expect(await screen.findByText("Web game")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Edit game" }));
    await userEvent.selectOptions(screen.getByLabelText("Kind"), "Other");
    await userEvent.click(screen.getByRole("button", { name: "Save game" }));
    await waitFor(() => expect(body(api.calls, "PATCH /api/games/21")).toMatchObject({ kind: "other" }));
  });

  it("shows the kind in the play form's game select", async () => {
    mockApi({
      ...auth,
      "GET /api/games": page([CATAN, VIDEO, WEB]),
      "GET /api/games/10": { status: 200, body: CATAN },
      "GET /api/games/players": players([ME, ANNA]),
      "GET /api/games/plays": page([]),
    });
    renderApp("/games/plays/new?game=10");
    const select = await screen.findByRole("combobox", { name: "Game" });
    await waitFor(() => expect(within(select).getAllByRole("option")).toHaveLength(4));
    const options = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual([
      "Choose a game",
      "Catan (2015) - Board game",
      "Doom (2015) - Computer game",
      "GeoGuessr (2015) - Web game",
    ]);
  });
});

// --- player group tags and play group inference (issue #118) ---------------------------------

/** A player tagged with the Friends group (id 1). */
const tagged = (p: Record<string, unknown>) => ({ ...p, group_id: 1, group_name: "Friends" });

describe("player group tags", () => {
  it("shows each player's group as a swatch and name, and PATCHes the group picked", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/games/players": players([ME, tagged(ANNA), BOB]),
      "GET /api/games/groups": groupList(() => [FRIENDS, WORK, OLD_WORK]),
      "PATCH /api/games/players/3": { status: 200, body: { ...BOB, group_id: 2, group_name: "Work" } },
    });
    renderApp("/games/players");
    const list = await screen.findByRole("list", { name: "Players" });
    const annaRow = within(list).getByRole("link", { name: "Anna" }).closest("li")!;
    expect(within(annaRow).getByTestId("player-group-tag")).toHaveTextContent("Friends");
    expect(within(annaRow).getByRole("combobox", { name: "Group of Anna" })).toHaveValue("1");
    // Untagged players show no tag, and the picker offers only active groups.
    const bobRow = within(list).getByRole("link", { name: "Bob" }).closest("li")!;
    expect(within(bobRow).queryByTestId("player-group-tag")).toBeNull();
    expect(within(bobRow).getByRole("combobox", { name: "Group of Bob" })).toHaveValue("");
    expect(within(bobRow).queryByRole("option", { name: "Old work (archived)" })).toBeNull();

    await userEvent.selectOptions(within(bobRow).getByRole("combobox", { name: "Group of Bob" }), "Work");
    await waitFor(() => expect(body(api.calls, "PATCH /api/games/players/3")).toEqual({ group_id: 2 }));
  });

  it("clears a player's group with an explicit null", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/games/players": players([ME, tagged(ANNA)]),
      "GET /api/games/groups": groupList(() => [FRIENDS]),
      "PATCH /api/games/players/2": { status: 200, body: ANNA },
    });
    renderApp("/games/players");
    const list = await screen.findByRole("list", { name: "Players" });
    const picker = within(list).getByRole("combobox", { name: "Group of Anna" });
    await userEvent.selectOptions(picker, "None");
    await waitFor(() => expect(body(api.calls, "PATCH /api/games/players/2")).toEqual({ group_id: null }));
  });

  it("sends the optional group with a new player, and leaves it out when none is chosen", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/games/players": players([ME]),
      "GET /api/games/groups": groupList(() => [FRIENDS, OLD_WORK]),
      "POST /api/games/players": { status: 201, body: tagged(player(4, "Cleo")) },
    });
    renderApp("/games/players");
    await screen.findByRole("list", { name: "Players" });
    const group = screen.getByRole("combobox", { name: "Group (optional)" });
    expect(within(group).queryByRole("option", { name: "Old work (archived)" })).toBeNull();
    await userEvent.type(screen.getByLabelText("New player name"), "Cleo");
    await userEvent.selectOptions(group, "Friends");
    await userEvent.click(screen.getByRole("button", { name: "Add player" }));
    await waitFor(() => expect(body(api.calls, "POST /api/games/players")).toEqual({ name: "Cleo", group_id: 1 }));
  });
});

describe("play group inference in the play form", () => {
  const roster = (items: unknown[]) => ({
    ...auth,
    "GET /api/games": page([CATAN]),
    "GET /api/games/10": { status: 200, body: CATAN },
    "GET /api/games/players": players(items),
    "GET /api/games/groups": { status: 200, body: { items: [FRIENDS, WORK] } },
    "GET /api/games/plays": page([]),
    "POST /api/games/plays": { status: 201, body: play(9) },
  });
  const NOTE = /Group inferred from the players: Friends\. Change or clear it\./;

  beforeEach(() => window.localStorage.clear());

  it("prefills the shared group with the note, and always sends group_id", async () => {
    const api = mockApi(roster([tagged(ME), tagged(ANNA), tagged(BOB)]));
    renderApp("/games/plays/new?game=10&player=2");
    expect(await screen.findByRole("combobox", { name: "Group" })).toHaveValue("1");
    expect(screen.getByText(NOTE)).toBeInTheDocument();
    expect(screen.getByText("A play gets a group when all its players share one tag.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    await waitFor(() => expect(body(api.calls, "POST /api/games/plays")).toMatchObject({ game_id: 10, group_id: 1 }));
  });

  it("sends null when the inferred group is cleared, and the note goes", async () => {
    const api = mockApi(roster([tagged(ME), tagged(ANNA)]));
    renderApp("/games/plays/new?game=10&player=2");
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Group" }), "No group");
    expect(screen.queryByText(NOTE)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    await waitFor(() => expect(body(api.calls, "POST /api/games/plays")).toMatchObject({ group_id: null }));
  });

  it("follows the players: no group while their tags differ, the shared one once they agree", async () => {
    mockApi(roster([tagged(ME), BOB, tagged(ANNA)]));
    renderApp("/games/plays/new?game=10&player=3");
    expect(await screen.findByRole("combobox", { name: "Group" })).toHaveValue("");
    expect(screen.queryByText(NOTE)).toBeNull();
    await userEvent.click(await screen.findByRole("button", { name: "Add Anna" }));
    expect(screen.getByRole("combobox", { name: "Group" })).toHaveValue("");
    await userEvent.click(screen.getByRole("button", { name: "Remove Bob" }));
    expect(screen.getByRole("combobox", { name: "Group" })).toHaveValue("1");
    expect(screen.getByText(NOTE)).toBeInTheDocument();
  });

  it("keeps the stored group when editing a play, without inferring again", async () => {
    const api = mockApi({
      ...roster([tagged(ME), tagged(ANNA)]),
      "GET /api/games/plays/9": { status: 200, body: play(9, { group_id: null }) },
      "PATCH /api/games/plays/9": { status: 200, body: play(9) },
    });
    renderApp("/games/plays/9/edit");
    expect(await screen.findByRole("combobox", { name: "Group" })).toHaveValue("");
    expect(screen.queryByText(NOTE)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Save play" }));
    await waitFor(() => expect(body(api.calls, "PATCH /api/games/plays/9")).toMatchObject({ group_id: null }));
  });

  it("infers the group from the players in a pure helper", () => {
    const roster = [tagged(ME), tagged(ANNA), BOB] as never;
    expect(inferGroup([1, 2], roster)).toEqual({ id: 1, name: "Friends" });
    expect(inferGroup([1, 3], roster)).toBeNull();
    expect(inferGroup([], roster)).toBeNull();
    const form = { ...emptyForm(7), gameId: 10, rows: [{ playerId: 1, name: "admin", score: "", rank: "", winner: false }] };
    expect(playGroupId(form, roster)).toBe(1);
    expect(playGroupId({ ...form, groupEdited: true, groupId: null }, roster)).toBeNull();
  });
});
