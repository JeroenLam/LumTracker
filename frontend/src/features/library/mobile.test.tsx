import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, mockViewport, renderApp, status, user, type Mocked } from "@/test/utils";

const auth = {
  "GET /api/auth/status": status({ authenticated: true, user }),
  "GET /api/me/preferences": { status: 200, body: { title_language: "english", ui_mode: "auto" } } as Mocked,
};

const season = (n: number) => ({
  season_number: n,
  year: 2020 + n,
  unit_count: 12,
  completed_count: 3,
  state: "watching",
  score: null,
});

function entry(id: number, over: Record<string, unknown> = {}) {
  return {
    id,
    status: "current",
    progress: 3,
    progress_volumes: null,
    score: null,
    notes: null,
    repeat_count: 0,
    started_on: null,
    completed_on: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    seasons: [season(1), season(2)],
    media: {
      id: 100 + id,
      title: `Title ${id}`,
      media_type: "anime",
      cover_url: null,
      genres: ["Action"],
      format: null,
      release_status: "releasing",
      unit_count: 12,
      volume_count: null,
    },
    ...over,
  };
}

const lib = (items: unknown[]) => ({
  "GET /api/library": { status: 200, body: { items, total: items.length, limit: 24, offset: 0 } } as Mocked,
  "GET /api/library/stats": {
    status: 200,
    body: { total: 2, by_status: { current: 2 }, by_type: { anime: 2 }, mean_score: null, minutes_watched: 0, units_consumed: {} },
  } as Mocked,
});

const queryOf = (fetchMock: { mock: { calls: unknown[][] } }) =>
  fetchMock.mock.calls
    .map((c) => new URL((c[0] as Request).url))
    .filter((u) => u.pathname === "/api/library")
    .at(-1)!.searchParams;

describe("library in the mobile layout", () => {
  beforeEach(() => {
    mockViewport({ narrow: true });
  });

  it("is a single-column list with +1 and collapsed seasons, and no grid/list toggle", async () => {
    const calls: string[] = [];
    mockApi({ ...auth, ...lib([entry(1), entry(2)]), "PATCH /api/library/1": () => (calls.push("patch"), { status: 200, body: entry(1, { progress: 4 }) }) });
    renderApp("/watch/library");
    const list = await screen.findByRole("list", { name: "Library entries" });
    expect(list.className).toContain("flex-col");
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    expect(screen.queryByRole("group", { name: "View" })).toBeNull();
    // Season rows start collapsed.
    expect(screen.queryByRole("list", { name: /Seasons of/ })).toBeNull();
    expect(screen.getAllByRole("button", { name: /Show seasons of/ })).toHaveLength(2);
    // The quick +1 is a large touch target.
    const plus = screen.getByRole("button", { name: "Add one episode to Title 1" });
    expect(plus).toHaveClass("min-h-12", "min-w-12");
    await userEvent.click(plus);
    await waitFor(() => expect(calls).toEqual(["patch"]));
  });

  it("moves filter and sort into a bottom sheet", async () => {
    const api = mockApi({ ...auth, ...lib([entry(1)]) });
    renderApp("/watch/library");
    await screen.findByRole("list", { name: "Library entries" });
    // Not in the page: the toolbar is replaced by one button.
    expect(screen.queryByRole("combobox", { name: "Sort by" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Hide completed" })).toBeNull();
    expect(screen.getByRole("searchbox", { name: "Search library" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Filter and sort/ }));
    const sheet = screen.getByRole("dialog", { name: "Filter and sort" });
    await userEvent.selectOptions(within(sheet).getByRole("combobox", { name: "Sort by" }), "title");
    await waitFor(() => expect(queryOf(api.fetchMock).get("sort")).toBe("title"));
    await userEvent.click(within(sheet).getByRole("button", { name: "Hide completed" }));
    await waitFor(() => expect(queryOf(api.fetchMock).get("hide_completed")).toBe("true"));
    expect(within(sheet).getByRole("button", { name: "Group by franchise" })).toBeInTheDocument();

    await userEvent.click(within(sheet).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    // The button shows how many filters are active.
    expect(screen.getByRole("button", { name: /Filter and sort\s*\d/ })).toBeInTheDocument();
  });

  it("keeps a genre typed in the sheet when it is closed right away", async () => {
    const api = mockApi({ ...auth, ...lib([entry(1)]) });
    renderApp("/watch/library");
    await userEvent.click(await screen.findByRole("button", { name: /Filter and sort/ }));
    await userEvent.type(screen.getByRole("combobox", { name: "Genre" }), "Drama");
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(queryOf(api.fetchMock).get("genre")).toBe("Drama"));
  });

  it("the desktop layout keeps the toolbar and the view toggle", async () => {
    mockViewport({ narrow: false });
    mockApi({ ...auth, ...lib([entry(1)]) });
    renderApp("/watch/library");
    expect(await screen.findByRole("combobox", { name: "Sort by" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "View" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Filter and sort/ })).toBeNull();
  });
});
