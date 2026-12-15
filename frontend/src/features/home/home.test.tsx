import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user } from "@/test/utils";
import { LAST_VISIT_KEY } from "@/features/calendar/lastVisit";
import { QUEUE_KEY } from "@/pwa/offlineQueue";
import { nextLabel } from "./labels";
import type { ContinueItem } from "./api";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

function media(id: number, over: Record<string, unknown> = {}) {
  return {
    id,
    title: `Show ${id}`,
    original_title: `Show ${id}`,
    media_type: "series",
    cover_url: null,
    genres: [],
    format: "tv",
    release_status: "releasing",
    unit_count: 12,
    units_out: 8,
    volume_count: null,
    year: 2021,
    ...over,
  };
}

function item(id: number, over: Record<string, unknown> = {}, mediaOver: Record<string, unknown> = {}): ContinueItem {
  return {
    entry: {
      id,
      status: "current",
      progress: 4,
      progress_volumes: null,
      score: null,
      notes: null,
      repeat_count: 0,
      started_on: null,
      completed_on: null,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
      seasons: [],
      media: media(100 + id, mediaOver),
    },
    next_unit: { unit_id: 9, kind: "episode", season_number: 2, number: 5, title: "The Return", released_at: "2026-01-01T00:00:00Z" },
    next_progress: 5,
    behind: 4,
    ...over,
  } as unknown as ContinueItem;
}

const base = {
  entry_count: 5,
  continue: [] as unknown[],
  new_since: { groups: [] as unknown[], total_units: 0, latest: null },
  upcoming: [] as unknown[],
  planned: [] as unknown[],
};
const home = (over: Record<string, unknown> = {}) => ({ "GET /api/home": { status: 200, body: { ...base, ...over } } });

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("home page", () => {
  it("is where / lands, with Home first in the navigation", async () => {
    mockApi({ ...auth, ...home() });
    const { router } = renderApp("/");
    await screen.findByRole("heading", { name: "Home" });
    expect(router.state.location.pathname).toBe("/watch/home");
    const links = within(screen.getByRole("navigation", { name: "Main" })).getAllByRole("link");
    expect(links[0]).toHaveTextContent("Home");
    expect(links[1]).toHaveTextContent("Library");
  });

  it("points a brand-new user at adding something", async () => {
    mockApi({ ...auth, ...home({ entry_count: 0 }) });
    renderApp("/watch/home");
    const add = await screen.findByRole("link", { name: "Add something" });
    expect(add).toHaveAttribute("href", "/watch/search");
    expect(screen.queryByRole("heading", { name: "Continue" })).not.toBeInTheDocument();
  });

  it("shows an empty state in every section", async () => {
    mockApi({ ...auth, ...home() });
    renderApp("/watch/home");
    expect(await screen.findByText(/all caught up/i)).toBeInTheDocument();
    expect(screen.getByText(/nothing new since your last visit/i)).toBeInTheDocument();
    expect(screen.getByText(/next seven days/i)).toBeInTheDocument();
    expect(screen.getByText(/nothing planned yet/i)).toBeInTheDocument();
  });

  it("splits continue into sections per media type in a fixed order", async () => {
    mockApi({
      ...auth,
      ...home({
        continue: [
          item(1, {}, { media_type: "manga", title: "M1" }),
          item(2, {}, { media_type: "series", title: "S1" }),
          item(3, {}, { media_type: "anime", title: "A1" }),
          item(4, {}, { media_type: "anime", title: "A2" }),
        ],
      }),
    });
    renderApp("/watch/home");
    await screen.findAllByTestId("continue-card");
    const heads = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(heads).toEqual(["Anime (2)", "Series (1)", "Manga (1)"]);
    const anime = screen.getByRole("region", { name: /Anime/ });
    expect(within(anime).getAllByTestId("continue-card")).toHaveLength(2);
    expect(screen.queryByRole("heading", { name: /Movies/ })).not.toBeInTheDocument();
  });

  it("renders continue cards with the next unit, behind badge and progress", async () => {
    mockApi({
      ...auth,
      ...home({
        continue: [item(1), item(2, { behind: 1, next_unit: null, next_progress: 5 }, { media_type: "manga", title: "Manga" })],
      }),
    });
    renderApp("/watch/home");
    const cards = (await screen.findAllByTestId("continue-card")) as [HTMLElement, HTMLElement];
    expect(cards).toHaveLength(2);
    expect(within(cards[0]).getByTestId("next-label")).toHaveTextContent("S02E05 - The Return");
    expect(within(cards[0]).getByTestId("behind-badge")).toHaveTextContent("4 behind");
    expect(within(cards[0]).getByRole("progressbar")).toBeInTheDocument();
    expect(within(cards[0]).getAllByRole("link")[0]).toHaveAttribute("href", "/watch/media/101");
    expect(within(cards[1]).getByTestId("next-label")).toHaveTextContent("Chapter 5");
    expect(within(cards[1]).queryByTestId("behind-badge")).not.toBeInTheDocument(); // 1 behind is the norm
  });

  it("+1 marks exactly the shown unit through the entry mutation", async () => {
    const api = mockApi({
      ...auth,
      ...home({ continue: [item(1)] }),
      "PATCH /api/library/1": { status: 200, body: item(1).entry },
    });
    renderApp("/watch/home");
    await userEvent.click(await screen.findByRole("button", { name: /S02E05 - The Return of Show 101/ }));
    await waitFor(() => expect(api.calls.some((c) => c.key === "PATCH /api/library/1")).toBe(true));
    expect(api.calls.find((c) => c.key === "PATCH /api/library/1")?.body).toEqual({ progress: 5 });
    // The page is refreshed afterwards.
    await waitFor(() => expect(api.calls.filter((c) => c.key === "GET /api/home").length).toBeGreaterThan(1));
  });

  it("queues the +1 offline and advances the card locally", async () => {
    mockApi({ ...auth, ...home({ continue: [item(1)] }) });
    renderApp("/watch/home");
    const button = await screen.findByRole("button", { name: /S02E05/ });
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    await userEvent.click(button);
    await waitFor(() => expect(JSON.parse(localStorage.getItem(QUEUE_KEY) ?? "[]")).toHaveLength(1));
    expect(JSON.parse(localStorage.getItem(QUEUE_KEY)!)[0]).toMatchObject({ entryId: 1, to: 5 });
    const card = screen.getByTestId("continue-card");
    await waitFor(() => expect(within(card).getByTestId("next-label")).toHaveTextContent("Episode 6"));
    expect(within(card).getByTestId("behind-badge")).toHaveTextContent("3 behind");
  });

  it("asks for the stored last-visit marker and can mark the news seen", async () => {
    localStorage.setItem(LAST_VISIT_KEY, "2026-02-01T00:00:00.000Z");
    const api = mockApi({
      ...auth,
      ...home({
        new_since: {
          groups: [
            { media: media(7, { title: "Fresh" }), kind: "episode", count: 2, first_number: 3, last_number: 4, announced_at: "2026-02-02T00:00:00Z" },
          ],
          total_units: 2,
          latest: "2026-02-02T00:00:00Z",
        },
      }),
    });
    renderApp("/watch/home");
    expect(await screen.findByText("2 new episodes (3–4)")).toBeInTheDocument();
    const req = api.fetchMock.mock.calls.map((c) => new URL((c[0] as Request).url)).find((u) => u.pathname === "/api/home")!;
    expect(req.searchParams.get("since")).toBe("2026-02-01T00:00:00.000Z");
    await userEvent.click(screen.getByRole("button", { name: "Mark all seen" }));
    expect(await screen.findByText("All caught up.")).toBeInTheDocument();
    expect(localStorage.getItem(LAST_VISIT_KEY)).toBe("2026-02-02T00:00:00Z");
  });

  it("lists upcoming releases and planned picks", async () => {
    mockApi({
      ...auth,
      ...home({
        upcoming: [
          { unit_id: 1, media: media(3, { title: "Airing" }), kind: "episode", season_number: 1, number: 6, title: null, released_at: "2026-12-14T18:00:00Z", consumed: false },
        ],
        planned: [item(9, {}, { title: "Someday" }).entry],
      }),
    });
    renderApp("/watch/home");
    const upcoming = await screen.findByRole("region", { name: "Coming up this week" });
    expect(within(upcoming).getByText("Airing")).toBeInTheDocument();
    expect(within(upcoming).getByText("S1 Episode 6")).toBeInTheDocument();
    const planned = screen.getByRole("region", { name: "Up next from your planned list" });
    expect(within(planned).getByRole("link", { name: /Someday/ })).toHaveAttribute("href", "/watch/media/109");
  });

  it("shows an error when the page cannot load", async () => {
    mockApi({ ...auth, "GET /api/home": { status: 500, body: { error: { message: "boom" } } } });
    renderApp("/watch/home");
    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });
});

describe("nextLabel", () => {
  it("covers seasons, flat episodes, chapters, films and unknown units", () => {
    const flat = item(1, { next_unit: { unit_id: 1, kind: "episode", season_number: 0, number: 7, title: null, released_at: null } });
    expect(nextLabel(flat)).toBe("Episode 7");
    expect(nextLabel(item(1))).toBe("S02E05 - The Return");
    expect(nextLabel(item(1, { next_unit: null, next_progress: 3 }, { media_type: "anime" }))).toBe("Episode 3");
    expect(nextLabel(item(1, { next_unit: null }, { media_type: "movie" }))).toBe("Movie");
  });
});
