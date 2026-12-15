import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

const summary = (id: number, title: string, type = "anime") => ({
  id,
  media_type: type,
  format: null,
  title,
  release_status: "finished",
  unit_count: 12,
  volume_count: null,
  cover_url: null,
  genres: [],
});

const media = (id: number, title: string) => ({
  ...summary(id, title),
  description: null,
  start_date: null,
  end_date: null,
  season: null,
  season_year: null,
  unit_duration_minutes: 24,
  country_of_origin: null,
  is_adult: false,
  average_score: null,
  metadata_refreshed_at: null,
  units_refreshed_at: null,
  titles: [],
  tags: [],
  credits: [],
  images: [],
  external_ids: [],
  units: [],
  relations: [],
  library_entry_id: null,
});

const part = (position: number, id: number, title: string, library: unknown, current = false, type = "anime") => ({
  position,
  media: summary(id, title, type),
  is_current: current,
  library,
});

const franchise = (over: Record<string, unknown> = {}) => ({
  title: "Show",
  size: 3,
  truncated: false,
  completed_parts: 1,
  parts: [
    part(1, 1, "Show", { entry_id: 1, status: "completed", score: null, progress: 12, progress_volumes: null }),
    part(2, 2, "Show 2", { entry_id: 2, status: "current", score: null, progress: 3, progress_volumes: null }, true),
    part(3, 3, "Show (Manga)", null, false, "manga"),
  ],
  ...over,
});

describe("franchise block", () => {
  it("lists parts in order with progress and links", async () => {
    mockApi({
      ...auth,
      "GET /api/media/2": { status: 200, body: media(2, "Show 2") },
      "GET /api/media/2/franchise": { status: 200, body: franchise() },
    });
    renderApp("/watch/media/2");
    const list = await screen.findByRole("list", { name: "Watch and read order" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("1.");
    expect(items[0]).toHaveTextContent("Completed · 12 / 12");
    expect(items[1]).toHaveAttribute("aria-current", "true");
    expect(items[1]).toHaveTextContent("Current · 3 / 12");
    expect(items[2]).toHaveTextContent("Not in your library");
    expect(within(items[0]!).getByRole("link", { name: "Show" })).toHaveAttribute("href", "/watch/media/1");
    expect(within(items[1]!).queryByRole("link")).toBeNull();
    expect(screen.getByText("1 of 3 completed")).toBeInTheDocument();
  });

  it("notes truncation", async () => {
    mockApi({
      ...auth,
      "GET /api/media/2": { status: 200, body: media(2, "Show 2") },
      "GET /api/media/2/franchise": { status: 200, body: franchise({ truncated: true, size: 250 }) },
    });
    renderApp("/watch/media/2");
    expect(await screen.findByText(/franchise has 250/)).toBeInTheDocument();
  });

  it("is hidden for a work without related works", async () => {
    mockApi({
      ...auth,
      "GET /api/media/2": { status: 200, body: media(2, "Show 2") },
      "GET /api/media/2/franchise": {
        status: 200,
        body: franchise({ parts: [part(1, 2, "Show 2", null, true)], size: 1 }),
      },
    });
    renderApp("/watch/media/2");
    await screen.findByRole("heading", { name: "Show 2" });
    expect(screen.queryByRole("heading", { name: /Franchise/ })).toBeNull();
  });
});

describe("library grouped by franchise", () => {
  const entry = (id: number, mediaId: number, title: string) => ({
    id,
    status: "current",
    progress: 1,
    progress_volumes: null,
    score: null,
    notes: null,
    repeat_count: 0,
    started_on: null,
    completed_on: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    media: summary(mediaId, title),
  });
  const stats = {
    status: 200,
    body: { total: 3, by_status: {}, by_type: {}, mean_score: null, minutes_watched: 0, units_consumed: {} },
  };

  it("toggles to franchise groups, keeping state in the URL", async () => {
    const { calls } = mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/library": {
        status: 200,
        body: { items: [entry(1, 1, "Show"), entry(2, 2, "Show 2")], total: 2, limit: 24, offset: 0 },
      },
      "GET /api/library/franchises": {
        status: 200,
        body: {
          items: [{ key: 1, title: "Show", size: 3, entries: [entry(1, 1, "Show"), entry(2, 2, "Show 2")] }],
          total: 1,
          limit: 24,
          offset: 0,
        },
      },
    });
    renderApp("/watch/library");
    await screen.findByRole("list", { name: "Library entries" });
    expect(calls.some((c) => c.key === "GET /api/library/franchises")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Group by franchise" }));
    const group = await screen.findByRole("region", { name: "Franchise Show" });
    expect(group).toHaveTextContent("2 of 3 in your library");
    expect(within(group).getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Group by franchise" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/1 franchise$/)).toBeInTheDocument();
  });

  it("starts grouped from the URL", async () => {
    mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/library/franchises": { status: 200, body: { items: [], total: 0, limit: 24, offset: 0 } },
    });
    renderApp("/watch/library?group=franchise");
    expect(await screen.findByText("Your library is empty.")).toBeInTheDocument();
  });
});
