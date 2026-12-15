import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const ok = (body: unknown): Mocked => ({ status: 200, body });

function media(over: Record<string, unknown> = {}) {
  return {
    id: 5,
    media_type: "movie",
    format: "movie",
    release_status: "finished",
    title: "The Matrix",
    original_title: "The Matrix",
    description: "A hacker learns the truth.",
    start_date: "1999-03-31",
    end_date: null,
    season: null,
    season_year: null,
    unit_count: 1,
    volume_count: null,
    unit_duration_minutes: null,
    country_of_origin: "US",
    is_adult: false,
    average_score: 82,
    metadata_refreshed_at: null,
    units_refreshed_at: null,
    titles: [],
    genres: [],
    tags: [],
    credits: [],
    images: [],
    external_ids: [
      {
        provider: "tmdb",
        external_id: "603",
        url: "https://www.themoviedb.org/movie/603",
      },
    ],
    units: [],
    relations: [],
    library_entry_id: null,
    ...over,
  };
}

const provider = (id: number, name: string, logo = `/${id}.jpg`) => ({
  id,
  name,
  logo_url: logo ? `https://image.tmdb.org/t/p/w92${logo}` : null,
});

const watch = (over: Record<string, unknown> = {}) => ({
  region: "US",
  link: "https://www.themoviedb.org/movie/603-the-matrix/watch?locale=US",
  flatrate: [provider(8, "Netflix"), provider(1899, "Max")],
  rent: [provider(2, "Apple TV")],
  buy: [provider(2, "Apple TV"), provider(3, "Google Play Movies", "")],
  free: [],
  ads: [provider(73, "Tubi TV")],
  attribution: "Streaming data provided by JustWatch",
  reason: null,
  ...over,
});

const regions = ok([
  { code: "DE", name: "Germany" },
  { code: "US", name: "United States" },
]);
const prefs = (region: string | null) =>
  ok({ title_language: "english", watch_region: region });

const base = {
  ...auth,
  "GET /api/media/5": ok(media()),
  "GET /api/watch/regions": regions,
  "GET /api/me/preferences": prefs("US"),
};

describe("where to watch (media page)", () => {
  it("shows provider chips grouped, the JustWatch link and the attribution", async () => {
    mockApi({ ...base, "GET /api/media/5/watch": ok(watch()) });
    renderApp("/watch/media/5");
    const heading = await screen.findByRole("heading", {
      name: "Where to watch",
    });
    const section = heading.closest("section") as HTMLElement;
    const stream = await within(section).findByRole("list", { name: "Stream" });
    expect(
      within(stream)
        .getAllByRole("img")
        .map((i) => i.getAttribute("alt")),
    ).toEqual(["Netflix", "Max"]);
    expect(within(stream).getAllByRole("img")[0]).toHaveAttribute(
      "src",
      "https://image.tmdb.org/t/p/w92/8.jpg",
    );
    expect(
      within(section).getByRole("list", { name: "Ads" }),
    ).toHaveTextContent("");
    expect(
      within(section).getByRole("list", { name: "Rent" }),
    ).toBeInTheDocument();
    // A provider without a logo falls back to its name.
    expect(
      within(section).getByRole("list", { name: "Buy" }),
    ).toHaveTextContent("Google Play Movies");
    expect(
      within(section).queryByRole("list", { name: "Free" }),
    ).not.toBeInTheDocument();
    expect(
      within(section).getByRole("link", { name: "More options" }),
    ).toHaveAttribute(
      "href",
      "https://www.themoviedb.org/movie/603-the-matrix/watch?locale=US",
    );
    expect(
      within(section).getByText("Streaming data provided by JustWatch"),
    ).toBeInTheDocument();
  });

  it("sits after the units/library and before the description", async () => {
    mockApi({ ...base, "GET /api/media/5/watch": ok(watch()) });
    renderApp("/watch/media/5");
    const watchHeading = await screen.findByRole("heading", {
      name: "Where to watch",
    });
    const description = screen.getByRole("heading", { name: "Description" });
    expect(
      watchHeading.compareDocumentPosition(description) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("renders nothing for works without a TMDB id", async () => {
    const { calls } = mockApi({
      ...base,
      "GET /api/media/5": ok(
        media({
          media_type: "anime",
          external_ids: [{ provider: "anilist", external_id: "1", url: null }],
        }),
      ),
    });
    renderApp("/watch/media/5");
    await screen.findByRole("heading", { level: 1, name: "The Matrix" });
    expect(
      screen.queryByRole("heading", { name: "Where to watch" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/JustWatch/)).not.toBeInTheDocument();
    expect(calls.some((c) => c.key.endsWith("/watch"))).toBe(false);
  });

  it("asks for a region when none is saved and saves the choice", async () => {
    let saved: string | null = null;
    const { calls } = mockApi({
      ...base,
      "GET /api/me/preferences": () => prefs(saved),
      "GET /api/media/5/watch": () =>
        saved
          ? ok(watch({ region: saved }))
          : ok({
              region: null,
              link: null,
              flatrate: [],
              rent: [],
              buy: [],
              free: [],
              ads: [],
              attribution: null,
              reason: "region not set",
            }),
      "PATCH /api/me/preferences": (req) => {
        saved = "DE";
        void req;
        return prefs("DE");
      },
    });
    renderApp("/watch/media/5");
    const picker = await screen.findByRole("combobox", { name: "Region" });
    expect(picker).toHaveValue("");
    await waitFor(() =>
      expect(
        within(picker).getByRole("option", { name: "Germany" }),
      ).toBeInTheDocument(),
    );
    expect(
      screen.getByText("Choose your country to see where this is available."),
    ).toBeInTheDocument();
    // Attribution is shown even before a region is chosen.
    expect(
      screen.getByText("Streaming data provided by JustWatch"),
    ).toBeInTheDocument();
    await userEvent.selectOptions(picker, "DE");
    expect(
      await screen.findByRole("list", { name: "Stream" }),
    ).toBeInTheDocument();
    expect(
      calls.find((c) => c.key === "PATCH /api/me/preferences")?.body,
    ).toEqual({ watch_region: "DE" });
    expect(screen.getByRole("combobox", { name: "Region" })).toHaveValue("DE");
  });

  it("changes the region from the section header", async () => {
    const { calls } = mockApi({
      ...base,
      "GET /api/media/5/watch": ok(watch()),
      "PATCH /api/me/preferences": prefs("DE"),
    });
    renderApp("/watch/media/5");
    const select = await screen.findByRole("combobox", { name: "Region" });
    await waitFor(() =>
      expect(
        within(select).getByRole("option", { name: "Germany" }),
      ).toBeInTheDocument(),
    );
    expect(select).toHaveValue("US");
    await userEvent.selectOptions(select, "DE");
    await waitFor(() =>
      expect(
        calls.find((c) => c.key === "PATCH /api/me/preferences")?.body,
      ).toEqual({ watch_region: "DE" }),
    );
    await waitFor(() =>
      expect(
        calls.filter((c) => c.key === "GET /api/media/5/watch").length,
      ).toBe(2),
    );
  });

  it("explains an empty result in the region", async () => {
    mockApi({
      ...base,
      "GET /api/media/5/watch": ok(
        watch({ flatrate: [], rent: [], buy: [], ads: [], link: null }),
      ),
    });
    renderApp("/watch/media/5");
    expect(
      await screen.findByText(
        "Not available to stream, rent or buy in this region.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "More options" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("Streaming data provided by JustWatch"),
    ).toBeInTheDocument();
  });

  it("explains why nothing could be looked up (source disabled)", async () => {
    mockApi({
      ...base,
      "GET /api/media/5/watch": ok(
        watch({
          flatrate: [],
          rent: [],
          buy: [],
          ads: [],
          link: null,
          attribution: null,
          reason: "source disabled",
        }),
      ),
    });
    renderApp("/watch/media/5");
    expect(
      await screen.findByText(/not available: source disabled/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Streaming data provided by JustWatch"),
    ).toBeInTheDocument();
  });

  it("shows a loading state, then an error without breaking the page", async () => {
    mockApi({
      ...base,
      "GET /api/media/5/watch": {
        status: 502,
        body: { error: { code: "bad_gateway", message: "TMDB failed: down" } },
      },
    });
    renderApp("/watch/media/5");
    expect(await screen.findByRole("status")).toBeInTheDocument();
    expect(await screen.findByText("TMDB failed: down")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: "The Matrix" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Streaming data provided by JustWatch"),
    ).toBeInTheDocument();
  });
});

describe("settings > streaming", () => {
  const settings = {
    ...auth,
    "GET /api/sources": ok([]),
    "GET /api/library/refresh": ok({ running: false, job: null }),
    "GET /api/watch/regions": regions,
  };

  it("shows the saved region and the attribution", async () => {
    mockApi({ ...settings, "GET /api/me/preferences": prefs("DE") });
    renderApp("/settings/general");
    expect(
      await screen.findByRole("heading", { name: "Streaming" }),
    ).toBeInTheDocument();
    const select = await screen.findByRole("combobox", { name: "Region" });
    await waitFor(() => expect(select).toHaveValue("DE"));
    expect(
      screen.getByText(/Streaming data provided by JustWatch/),
    ).toBeInTheDocument();
  });

  it("saves a new region with PATCH", async () => {
    let region: string | null = null;
    const { calls } = mockApi({
      ...settings,
      "GET /api/me/preferences": () => prefs(region),
      "PATCH /api/me/preferences": () => {
        region = "US";
        return prefs("US");
      },
    });
    renderApp("/settings/general");
    const select = await screen.findByRole("combobox", { name: "Region" });
    await waitFor(() =>
      expect(
        within(select).getByRole("option", { name: "United States" }),
      ).toBeInTheDocument(),
    );
    await userEvent.selectOptions(select, "US");
    await waitFor(() =>
      expect(screen.getByRole("combobox", { name: "Region" })).toHaveValue(
        "US",
      ),
    );
    expect(
      calls.find((c) => c.key === "PATCH /api/me/preferences")?.body,
    ).toEqual({ watch_region: "US" });
  });

  it("shows the error when saving fails", async () => {
    mockApi({
      ...settings,
      "GET /api/me/preferences": prefs(null),
      "PATCH /api/me/preferences": {
        status: 422,
        body: { error: { code: "invalid", message: "unknown region" } },
      },
    });
    renderApp("/settings/general");
    const select = await screen.findByRole("combobox", { name: "Region" });
    await waitFor(() =>
      expect(
        within(select).getByRole("option", { name: "Germany" }),
      ).toBeInTheDocument(),
    );
    await userEvent.selectOptions(select, "DE");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "unknown region",
    );
  });
});
