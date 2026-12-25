import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import type { SearchResponse, SearchResult } from "./api";
import { addBody, resultKey } from "./api";
import { mockApi, renderApp, status, user } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

function result(over: Partial<SearchResult> = {}): SearchResult {
  return {
    media_type: "anime",
    title: "Frieren",
    original_title: "Frieren",
    format: "tv",
    year: 2023,
    cover_url: "https://img.example/f.jpg",
    description: "An elf mage after the quest.",
    sources: [
      {
        provider: "anilist",
        external_id: "154587",
        title: "Frieren",
        url: "https://anilist.co/anime/154587",
      },
    ],
    media_id: null,
    in_library: false,
    library_entry_id: null,
    ...over,
  };
}

function response(
  results: SearchResult[],
  providers: SearchResponse["providers"] = [],
): SearchResponse {
  return {
    query: "frieren",
    results,
    message: null,
    providers: providers.length
      ? providers
      : [
          {
            provider: "anilist",
            display_name: "AniList",
            status: "ok",
            count: results.length,
            error: null,
          },
        ],
  };
}

const entry = { id: 11 };

describe("search page", () => {
  afterEach(() => vi.useRealTimers());

  it("shows a prompt, then debounces typing into one request and syncs the URL", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/search": { status: 200, body: response([result()]) },
    });
    const { router } = renderApp("/watch/search");
    const box = await screen.findByLabelText("Search for a title");
    expect(screen.getByText(/type a title/i)).toBeInTheDocument();

    await userEvent.type(box, "frieren");
    expect(api.calls.filter((c) => c.key === "GET /api/search")).toHaveLength(
      0,
    );

    expect(
      await screen.findByRole("heading", { name: "Frieren" }),
    ).toBeInTheDocument();
    expect(api.calls.filter((c) => c.key === "GET /api/search")).toHaveLength(
      1,
    );
    expect(router.state.location.search).toBe("?q=frieren");
  });

  it("searches immediately on Enter and clears results when emptied", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/search": { status: 200, body: response([result()]) },
    });
    renderApp("/watch/search");
    const box = await screen.findByLabelText("Search for a title");
    await userEvent.type(box, "x{Enter}");
    await screen.findByRole("heading", { name: "Frieren" });
    await userEvent.clear(box);
    expect(await screen.findByText(/type a title/i)).toBeInTheDocument();
    expect(api.calls.filter((c) => c.key === "GET /api/search").length).toBe(1);
  });

  it("reads q and type from the URL and builds tabs from the media type config", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/search": { status: 200, body: response([result()]) },
    });
    const { router } = renderApp("/read/search?q=frieren&type=manga");
    await screen.findByRole("heading", { name: "Frieren" });
    expect(
      (await api.calls.find((c) => c.key === "GET /api/search")) &&
        api.fetchMock.mock.calls.at(-1),
    ).toBeTruthy();
    const url = String((api.fetchMock.mock.calls.at(-1)![0] as Request).url);
    expect(url).toContain("q=frieren");
    expect(url).toContain("type=manga");

    const group = screen.getByRole("group", { name: "Media type" });
    expect(
      within(group)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["All", "Manga", "Books"]);
    expect(url).toContain("module=read");
    expect(
      within(group).getByRole("button", { name: "Manga" }),
    ).toHaveAttribute("aria-pressed", "true");

    await userEvent.click(within(group).getByRole("button", { name: "All" }));
    await waitFor(() =>
      expect(router.state.location.search).toBe("?q=frieren"),
    );
    await userEvent.click(within(group).getByRole("button", { name: "Manga" }));
    await waitFor(() =>
      expect(router.state.location.search).toBe("?q=frieren&type=manga"),
    );
  });

  it("renders cards with meta, sources and a cover fallback", async () => {
    mockApi({
      ...auth,
      "GET /api/search": {
        status: 200,
        body: response([
          result(),
          result({
            title: "Bare",
            cover_url: null,
            description: null,
            year: null,
            format: null,
            sources: [
              { provider: "jikan", external_id: "1", title: "Bare", url: null },
            ],
          }),
        ]),
      },
    });
    renderApp("/watch/search?q=f");
    await screen.findByRole("heading", { name: "Frieren" });
    expect(screen.getByText("Anime · 2023 · tv")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "anilist" })).toHaveAttribute(
      "href",
      "https://anilist.co/anime/154587",
    );
    expect(screen.getByText("jikan")).toBeInTheDocument();
    expect(screen.getAllByTestId("cover-fallback")).toHaveLength(1);
    // broken image falls back too
    const img = screen.getByAltText("Cover of Frieren");
    act(() => img.dispatchEvent(new Event("error")));
    await waitFor(() =>
      expect(screen.getAllByTestId("cover-fallback")).toHaveLength(2),
    );
  });

  it("shows degraded providers alongside results", async () => {
    mockApi({
      ...auth,
      "GET /api/search": {
        status: 200,
        body: response(
          [result()],
          [
            {
              provider: "anilist",
              display_name: "AniList",
              status: "ok",
              count: 1,
              error: null,
            },
            {
              provider: "jikan",
              display_name: "MyAnimeList",
              status: "timed_out",
              count: 0,
              error: "timed out after 30s",
            },
            {
              provider: "mangadex",
              display_name: "MangaDex",
              status: "failed",
              count: 0,
              error: "HTTP 500",
            },
          ],
        ),
      },
    });
    renderApp("/watch/search?q=f");
    const strip = await screen.findByRole("group", { name: "Provider status" });
    expect(
      within(strip)
        .getByText(/AniList/)
        .closest("li"),
    ).toHaveTextContent("AniList: ok (1)");
    expect(strip).toHaveTextContent("MyAnimeList: timed out after 30s");
    expect(strip).not.toHaveTextContent("timed out - timed out");
    expect(strip).toHaveTextContent("MangaDex: failed - HTTP 500");
    expect(strip).toHaveTextContent(/may be incomplete/i);
    expect(
      screen.getByRole("heading", { name: "Frieren" }),
    ).toBeInTheDocument();
  });

  it("does not warn when every provider is fine", async () => {
    mockApi({
      ...auth,
      "GET /api/search": { status: 200, body: response([result()]) },
    });
    renderApp("/watch/search?q=f");
    await screen.findByRole("heading", { name: "Frieren" });
    expect(screen.queryByText(/may be incomplete/i)).not.toBeInTheDocument();
  });

  it("shows loading, no-results and error states", async () => {
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const { fetchMock } = mockApi({
      ...auth,
      "GET /api/search": { status: 200, body: response([]) },
    });
    const inner = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (input, init) => {
      if (String((input as Request).url).includes("/api/search")) await gate;
      return inner(input, init);
    });
    const first = renderApp("/watch/search?q=zzz");
    expect(await screen.findByText("Searching")).toBeInTheDocument();
    release();
    expect(await screen.findByText(/No results for/)).toBeInTheDocument();
    first.unmount();

    mockApi({
      ...auth,
      "GET /api/search": {
        status: 500,
        body: { error: { message: "providers exploded" } },
      },
    });
    renderApp("/watch/search?q=zzz");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "providers exploded",
    );
  });
});

describe("add to library", () => {
  it("adds by provider reference with the chosen status, then shows In library", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/search": { status: 200, body: response([result()]) },
      "POST /api/library": { status: 201, body: entry },
      "GET /api/library": {
        status: 200,
        body: { items: [], total: 0, limit: 50, offset: 0 },
      },
    });
    renderApp("/watch/search?q=frieren");
    await screen.findByRole("heading", { name: "Frieren" });
    await userEvent.selectOptions(
      screen.getByLabelText("Status for Frieren"),
      "current",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Add Frieren to library" }),
    );
    expect(await screen.findByText("In library")).toBeInTheDocument();
    expect(api.calls.find((c) => c.key === "POST /api/library")!.body).toEqual({
      provider: "anilist",
      external_id: "154587",
      media_type: "anime",
      status: "current",
    });
    expect(
      screen.queryByRole("button", { name: /Add Frieren/ }),
    ).not.toBeInTheDocument();
  });

  it("adds by media_id when the work is already known", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/search": {
        status: 200,
        body: response([result({ media_id: 7 })]),
      },
      "POST /api/library": { status: 201, body: entry },
    });
    renderApp("/watch/search?q=frieren");
    await screen.findByRole("heading", { name: "Frieren" });
    await userEvent.click(
      screen.getByRole("button", { name: "Add Frieren to library" }),
    );
    await screen.findByText("In library");
    expect(api.calls.find((c) => c.key === "POST /api/library")!.body).toEqual({
      media_id: 7,
      status: "planning",
    });
  });

  it("treats 409 as already in library", async () => {
    let added = false;
    mockApi({
      ...auth,
      "GET /api/search": () => ({
        status: 200,
        body: response([
          result({
            media_id: 7,
            in_library: added,
            library_entry_id: added ? 3 : null,
          }),
        ]),
      }),
      "POST /api/library": () => {
        added = true;
        return {
          status: 409,
          body: { error: { code: "conflict", message: "Already in library" } },
        };
      },
    });
    renderApp("/watch/search?q=frieren");
    await screen.findByRole("heading", { name: "Frieren" });
    await userEvent.click(
      screen.getByRole("button", { name: "Add Frieren to library" }),
    );
    expect(await screen.findByText("In library")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("reports other add failures and lets the user retry", async () => {
    mockApi({
      ...auth,
      "GET /api/search": { status: 200, body: response([result()]) },
      "POST /api/library": {
        status: 502,
        body: { error: { code: "bad_gateway", message: "Provider failed" } },
      },
    });
    renderApp("/watch/search?q=frieren");
    await screen.findByRole("heading", { name: "Frieren" });
    await userEvent.click(
      screen.getByRole("button", { name: "Add Frieren to library" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Provider failed",
    );
    expect(
      screen.getByRole("button", { name: "Add Frieren to library" }),
    ).toBeEnabled();
  });

  it("shows In library for results already tracked", async () => {
    mockApi({
      ...auth,
      "GET /api/search": {
        status: 200,
        body: response([
          result({ media_id: 7, in_library: true, library_entry_id: 3 }),
        ]),
      },
    });
    renderApp("/watch/search?q=frieren");
    expect(await screen.findByText("In library")).toBeInTheDocument();
    expect(
      within(screen.getByRole("list", { name: "Search results" })).queryByRole(
        "button",
        { name: /Add/ },
      ),
    ).not.toBeInTheDocument();
  });
});

describe("helpers", () => {
  it("builds request bodies and keys", () => {
    expect(addBody(result({ media_id: 4 }), "planning")).toEqual({
      media_id: 4,
      status: "planning",
    });
    expect(() => addBody(result({ sources: [] }), "planning")).toThrow(
      /no provider/,
    );
    expect(resultKey(result({ media_id: 4 }))).toBe("media:4");
    expect(resultKey(result())).toBe("anilist:154587:anime");
    expect(resultKey(result({ sources: [] }))).toBe("anime:Frieren");
  });

  it("summarises turned-off sources with a link to settings, not as failures", async () => {
    mockApi({
      ...auth,
      "GET /api/search": {
        status: 200,
        body: response(
          [result()],
          [
            {
              provider: "anilist",
              display_name: "AniList",
              status: "ok",
              count: 1,
              error: null,
            },
            {
              provider: "jikan",
              display_name: "Jikan",
              status: "disabled",
              count: 0,
              error: null,
            },
            {
              provider: "tmdb",
              display_name: "TMDB",
              status: "disabled",
              count: 0,
              error: null,
            },
          ],
        ),
      },
      "GET /api/sources": { status: 200, body: [] },
    });
    renderApp("/watch/search?q=frieren");
    expect(await screen.findByText(/2 sources turned off/)).toBeInTheDocument();
    expect(screen.queryByText(/did not respond/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Jikan/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("link", { name: "manage" }));
    expect(
      await screen.findByRole("heading", { name: "Settings" }),
    ).toBeInTheDocument();
  });

  it("explains an empty result when every source is turned off", async () => {
    mockApi({
      ...auth,
      "GET /api/search": {
        status: 200,
        body: {
          ...response(
            [],
            [
              {
                provider: "jikan",
                display_name: "Jikan",
                status: "disabled",
                count: 0,
                error: null,
              },
            ],
          ),
          message:
            "All sources for anime are turned off. Turn one on in Settings to search.",
        },
      },
    });
    renderApp("/watch/search?q=frieren");
    expect(
      await screen.findByText(/All sources for anime are turned off/),
    ).toBeInTheDocument();
    expect(screen.getByText(/1 source turned off/)).toBeInTheDocument();
  });
});
