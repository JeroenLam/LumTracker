import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { DiscoverResponse } from "./api";
import type { SearchResult } from "@/features/search/api";
import { mockApi, renderApp, status, user } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

function result(over: Partial<SearchResult> = {}): SearchResult {
  return {
    media_type: "anime",
    title: "Demon Slayer",
    original_title: "Demon Slayer",
    format: "tv",
    year: 2019,
    cover_url: null,
    description: null,
    sources: [{ provider: "anilist", external_id: "101922", title: "Demon Slayer", url: null }],
    media_id: null,
    in_library: false,
    library_entry_id: null,
    ...over,
  };
}

function response(over: Partial<DiscoverResponse> = {}): DiscoverResponse {
  return {
    kind: "seasonal",
    season: "fall",
    year: 2026,
    because: null,
    results: [result()],
    providers: [{ provider: "anilist", display_name: "AniList", status: "ok", count: 1, error: null }],
    ...over,
  };
}

const ok = (body: unknown) => ({ status: 200, body });
const lastUrl = (api: ReturnType<typeof mockApi>) =>
  new URL((api.fetchMock.mock.calls.at(-1)![0] as Request).url);

const libraryPage = {
  items: [
    { id: 11, media: { id: 1, title: "Frieren", media_type: "anime" } },
    { id: 12, media: { id: 2, title: "Berserk", media_type: "manga" } },
  ],
  total: 2,
  limit: 50,
  offset: 0,
};

describe("discover page", () => {
  it("is in the navigation and opens on the seasonal tab", async () => {
    const api = mockApi({ ...auth, "GET /api/discover": ok(response()) });
    renderApp("/watch/discover");
    expect(await screen.findByRole("heading", { name: "Demon Slayer" })).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Discover" })).toHaveAttribute(
      "href",
      "/watch/discover",
    );
    expect(screen.getByRole("tab", { name: "Seasonal" })).toHaveAttribute("aria-selected", "true");
    expect(lastUrl(api).searchParams.get("kind")).toBe("seasonal");
    // seasonal is anime only: no media type picker
    expect(screen.queryByRole("group", { name: "Media type" })).toBeNull();
  });

  it("switches tabs through the URL and filters trending by media type", async () => {
    const api = mockApi({ ...auth, "GET /api/discover": ok(response({ kind: "trending" })) });
    const { router } = renderApp("/watch/discover");
    await userEvent.click(await screen.findByRole("tab", { name: "Trending" }));
    await waitFor(() => expect(router.state.location.search).toBe("?tab=trending"));
    await screen.findByRole("list", { name: "Trending works" });
    expect(lastUrl(api).searchParams.get("kind")).toBe("trending");

    await userEvent.click(within(screen.getByRole("group", { name: "Media type" })).getByRole("button", { name: "Movies" }));
    await waitFor(() => expect(lastUrl(api).searchParams.get("type")).toBe("movie"));
    expect(router.state.location.search).toBe("?tab=trending&type=movie");

    await userEvent.click(screen.getByRole("tab", { name: "Seasonal" }));
    await waitFor(() => expect(lastUrl(api).searchParams.get("kind")).toBe("seasonal"));
  });

  it("reads the tab from the URL", async () => {
    const api = mockApi({ ...auth, "GET /api/discover": ok(response({ kind: "popular" })) });
    renderApp("/watch/discover?tab=popular&type=anime");
    await screen.findByRole("list", { name: "Popular works" });
    expect(screen.getByRole("tab", { name: "Popular" })).toHaveAttribute("aria-selected", "true");
    expect(lastUrl(api).searchParams.get("type")).toBe("anime");
  });

  it("adds a work to the library and flips the card", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/discover": ok(response()),
      "POST /api/library": { status: 201, body: { id: 21 } },
    });
    renderApp("/watch/discover");
    await userEvent.click(await screen.findByRole("button", { name: "Add Demon Slayer to library" }));
    expect(await screen.findByText("In library")).toBeInTheDocument();
    const post = api.calls.find((c) => c.key === "POST /api/library")!;
    expect(post.body).toEqual({ provider: "anilist", external_id: "101922", media_type: "anime", status: "planning" });
  });

  it("shows degraded providers and the empty state", async () => {
    mockApi({
      ...auth,
      "GET /api/discover": ok(
        response({
          results: [],
          providers: [
            { provider: "jikan", display_name: "Jikan", status: "timed_out", count: 0, error: "timed out after 30s" },
          ],
        }),
      ),
    });
    renderApp("/watch/discover");
    expect(await screen.findByText("Nothing new to suggest right now.")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Provider status" })).toHaveTextContent("Jikan: timed out");
    expect(screen.getByText(/may be incomplete/i)).toBeInTheDocument();
  });

  it("shows an error when the request fails", async () => {
    mockApi({ ...auth, "GET /api/discover": { status: 500, body: { error: { code: "x", message: "Boom" } } } });
    renderApp("/watch/discover");
    expect(await screen.findByRole("alert")).toHaveTextContent("Boom");
  });
});

describe("because you liked", () => {
  it("lists library entries, defaults to the first and refetches on change", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/library": ok(libraryPage),
      "GET /api/discover": ok(response({ kind: "because", because: { media_id: 1, title: "Frieren", media_type: "anime" } })),
    });
    const { router } = renderApp("/watch/discover?tab=because");
    expect(await screen.findByText("Frieren", { selector: "strong" })).toBeInTheDocument();
    expect(lastUrl(api).searchParams.get("entry_id")).toBe("11");
    expect(lastUrl(api).searchParams.get("type")).toBeNull();
    expect(screen.queryByRole("group", { name: "Media type" })).toBeNull();

    await userEvent.selectOptions(screen.getByLabelText("Because you liked"), "Berserk");
    await waitFor(() => expect(lastUrl(api).searchParams.get("entry_id")).toBe("12"));
    expect(router.state.location.search).toContain("entry=12");
  });

  it("uses the entry from the URL and tells an empty library what to do", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/library": ok(libraryPage),
      "GET /api/discover": ok(response({ kind: "because" })),
    });
    renderApp("/watch/discover?tab=because&entry=12");
    await screen.findByRole("list", { name: "Recommendations" });
    expect(lastUrl(api).searchParams.get("entry_id")).toBe("12");
    expect(screen.getByLabelText("Because you liked")).toHaveValue("12");
  });

  it("asks for a library entry when there is none", async () => {
    mockApi({ ...auth, "GET /api/library": ok({ items: [], total: 0, limit: 50, offset: 0 }) });
    renderApp("/watch/discover?tab=because");
    expect(await screen.findByText(/add something to your library/i)).toBeInTheDocument();
  });

  it("surfaces a library error", async () => {
    mockApi({ ...auth, "GET /api/library": { status: 500, body: { error: { code: "x", message: "Down" } } } });
    renderApp("/watch/discover?tab=because");
    expect(await screen.findByRole("alert")).toHaveTextContent("Down");
  });
});

describe("similar works on the media page", () => {
  const media = {
    id: 5,
    media_type: "anime",
    format: null,
    title: "Frieren",
    release_status: "finished",
    unit_count: 12,
    volume_count: null,
    cover_url: null,
    genres: [],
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
  };

  it("shows recommendations for the work", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/media/5": ok(media),
      "GET /api/media/5/franchise": ok({ title: "F", size: 1, truncated: false, completed_parts: 0, parts: [] }),
      "GET /api/discover": ok(response({ kind: "because" })),
    });
    renderApp("/watch/media/5");
    const list = await screen.findByRole("list", { name: "Similar works" });
    expect(within(list).getByRole("heading", { name: "Demon Slayer" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Similar works" })).toBeInTheDocument();
    const url = lastUrl(api);
    expect(url.searchParams.get("kind")).toBe("because");
    expect(url.searchParams.get("media_id")).toBe("5");
    expect(url.searchParams.get("limit")).toBe("6");
  });

  it("stays hidden when there is nothing to suggest or the request fails", async () => {
    mockApi({
      ...auth,
      "GET /api/media/5": ok(media),
      "GET /api/media/5/franchise": ok({ title: "F", size: 1, truncated: false, completed_parts: 0, parts: [] }),
      "GET /api/discover": ok(response({ kind: "because", results: [] })),
    });
    renderApp("/watch/media/5");
    await screen.findByRole("heading", { name: "Frieren" });
    await waitFor(() => expect(screen.queryByRole("heading", { name: "Similar works" })).toBeNull());
  });

  it("stays hidden on error", async () => {
    mockApi({
      ...auth,
      "GET /api/media/5": ok(media),
      "GET /api/media/5/franchise": ok({ title: "F", size: 1, truncated: false, completed_parts: 0, parts: [] }),
      "GET /api/discover": { status: 502, body: { error: { code: "x", message: "bad" } } },
    });
    renderApp("/watch/media/5");
    await screen.findByRole("heading", { name: "Frieren" });
    expect(screen.queryByRole("heading", { name: "Similar works" })).toBeNull();
  });
});
