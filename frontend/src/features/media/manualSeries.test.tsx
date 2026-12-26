import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, mockViewport, renderApp, status, user, type Mocked } from "@/test/utils";
import { EMPTY_MANUAL_SERIES, parseSeasons, validateManualSeries } from "./manualSeries";

const auth = {
  "GET /api/auth/status": status({ authenticated: true, user }),
  "GET /api/me/preferences": { status: 200, body: { title_language: "english", ui_mode: "auto" } } as Mocked,
  "GET /api/groups": { status: 200, body: { items: [] } } as Mocked,
};
const ok = (body: unknown): Mocked => ({ status: 200, body });
const created = (id: number, warnings: string[] = []): Mocked => ({
  status: 201,
  body: { id, media_type: "anime", title: "Sample Series", warnings },
});
const duplicate = (mediaId: number): Mocked => ({
  status: 409,
  body: {
    error: {
      code: "conflict",
      message: "A manual series with this title already exists",
      request_id: null,
      details: { media_id: mediaId, title: "Sample Series" },
    },
  },
});
const noResults = { query: "Sample Series", results: [], message: null, providers: [] };

/** A hand-made series as `GET /api/media/:id` answers it. */
function manualSeries(over: Record<string, unknown> = {}) {
  return {
    id: 42,
    media_type: "anime",
    format: null,
    release_status: "releasing",
    title: "Sample Series",
    original_title: "Sample Series",
    description: null,
    start_date: "2012-01-01",
    end_date: null,
    season: null,
    season_year: null,
    unit_count: null,
    latest_chapter: null,
    latest_chapter_source: null,
    latest_chapter_at: null,
    volume_count: null,
    unit_duration_minutes: null,
    country_of_origin: null,
    is_adult: false,
    average_score: null,
    metadata_refreshed_at: null,
    units_refreshed_at: null,
    subtitle: null,
    publisher: null,
    language: null,
    edition: null,
    source: "manual",
    titles: [],
    genres: [],
    tags: [],
    credits: [],
    images: [],
    external_ids: [],
    units: [],
    relations: [],
    library_entry_id: null,
    ...over,
  };
}

describe("season lines", () => {
  it("reads one season per line and ignores blank lines", () => {
    expect(parseSeasons("1: 8\n\n  2:21  \n")).toEqual({
      seasons: [
        { number: 1, episodes: 8 },
        { number: 2, episodes: 21 },
      ],
      error: null,
    });
    expect(parseSeasons("")).toEqual({ seasons: [], error: null });
  });

  it("names the line that is not a season, season number, episode count or repeat", () => {
    expect(parseSeasons("1: 8\nSeason 2: 21").error).toBe(
      "Line 2 must be a season number, an optional name, a colon and the episodes out, such as 1 First Season Name: 8 or 1: 8.",
    );
    expect(parseSeasons("1 8").error).toMatch(/^Line 1 must be/);
    expect(parseSeasons("0: 8").error).toBe("Line 1: the season number must be from 1 to 99.");
    expect(parseSeasons("100: 8").error).toBe("Line 1: the season number must be from 1 to 99.");
    expect(parseSeasons("1: 0").error).toBe("Line 1: the episodes out must be from 1 to 2000.");
    expect(parseSeasons("\n1: 2001").error).toBe("Line 2: the episodes out must be from 1 to 2000.");
    expect(parseSeasons("1: 8\n\n1: 9").error).toBe("Line 3: season 1 is listed twice.");
  });
});

describe("season lines with names", () => {
  it("reads a name between the number and the colon, and the name is optional", () => {
    expect(parseSeasons("1 First Season Name: 8\n2: 21\n3   Sample Arc Two :10")).toEqual({
      seasons: [
        { number: 1, episodes: 8, name: "First Season Name" },
        { number: 2, episodes: 21 },
        { number: 3, episodes: 10, name: "Sample Arc Two" },
      ],
      error: null,
    });
  });

  it("keeps colons inside a name, since the episodes follow the last colon", () => {
    expect(parseSeasons("1 Sample: Part One: 8").seasons).toEqual([
      { number: 1, episodes: 8, name: "Sample: Part One" },
    ]);
  });

  it("treats a blank name as no name", () => {
    expect(parseSeasons("1 : 8").seasons).toEqual([{ number: 1, episodes: 8 }]);
  });

  it("names the line with a name that has no colon, no number or a name before the number", () => {
    expect(parseSeasons("1 First Season Name 8").error).toMatch(/^Line 1 must be a season number/);
    expect(parseSeasons("First Season Name 1: 8").error).toMatch(/^Line 1 must be a season number/);
    expect(parseSeasons("1First: 8").error).toMatch(/^Line 1 must be a season number/);
    expect(parseSeasons("1 Sample: 8\n2 Sample Two: x").error).toMatch(/^Line 2 must be a season number/);
  });

  it("checks duplicates by number whatever the names are", () => {
    expect(parseSeasons("1 First: 8\n2 Second: 9\n1 Other: 2").error).toBe("Line 3: season 1 is listed twice.");
  });

  it("refuses a name longer than the server stores, naming the line", () => {
    const long = "x".repeat(257);
    expect(parseSeasons(`1: 8\n2 ${long}: 9`).error).toBe("Line 2: the season name can be at most 256 characters.");
    expect(parseSeasons(`2 ${"x".repeat(256)}: 9`).error).toBeNull();
  });

  it("sends the names in the add request, and leaves out a season without one", () => {
    const checked = validateManualSeries({
      ...EMPTY_MANUAL_SERIES,
      title: "Sample Series",
      seasons: "1 First Season Name: 8\n2: 21",
    });
    expect(checked.body?.seasons).toEqual([
      { number: 1, episodes: 8, name: "First Season Name" },
      { number: 2, episodes: 21 },
    ]);
  });
});

describe("validating the add form", () => {
  it("builds the request body from the form", () => {
    const checked = validateManualSeries({
      ...EMPTY_MANUAL_SERIES,
      title: "  Sample Series ",
      year: "2012",
      status: "releasing",
      announcedTotal: "",
      seasons: "1: 8\n2: 21\n3: 10",
      description: "  ",
      coverUrl: "https://covers.example.org/sample-series.jpg",
    });
    expect(checked.errors).toBeNull();
    expect(checked.body).toEqual({
      media_type: "anime",
      title: "Sample Series",
      year: 2012,
      description: null,
      cover_url: "https://covers.example.org/sample-series.jpg",
      release_status: "releasing",
      announced_total: null,
      seasons: [
        { number: 1, episodes: 8 },
        { number: 2, episodes: 21 },
        { number: 3, episodes: 10 },
      ],
    });
  });

  it("gives the messages the server would, one per field", () => {
    const bad = validateManualSeries({
      ...EMPTY_MANUAL_SERIES,
      title: "",
      year: "0",
      announcedTotal: "0",
      seasons: "1: 8\n1: 9",
      coverUrl: "ftp://example.org/a.jpg",
    });
    expect(bad.body).toBeNull();
    expect(bad.errors).toEqual({
      title: "A series needs a title.",
      year: "Year must be a whole number between 1 and 9999.",
      announcedTotal: "The announced total must be a whole number of 1 or more.",
      seasons: "Line 2: season 1 is listed twice.",
      coverUrl: "The cover must be an http or https image URL.",
    });
  });
});

describe("Can't find it? on anime and series searches", () => {
  it("offers the action on a Watch anime search and prefills the title", async () => {
    const api = mockApi({ ...auth, "GET /api/search": ok(noResults) });
    renderApp("/watch/search?q=Sample%20Series&type=anime");
    await userEvent.click(await screen.findByRole("button", { name: "Add a series manually" }));
    const form = await screen.findByRole("form", { name: "Add a series manually" });
    expect(within(form).getByLabelText(/Title/)).toHaveValue("Sample Series");
    expect(within(form).getByLabelText("Type")).toHaveValue("anime");
    expect(api.calls.some((c) => c.key === "POST /api/media/manual/series")).toBe(false);
  });

  it("offers the action on an all-types Watch search and on the series tab", async () => {
    mockApi({ ...auth, "GET /api/search": ok(noResults) });
    const first = renderApp("/watch/search?q=Sample%20Series");
    expect(await screen.findByRole("button", { name: "Add a series manually" })).toBeInTheDocument();
    first.unmount();

    renderApp("/watch/search?q=Sample%20Series&type=series");
    await userEvent.click(await screen.findByRole("button", { name: "Add a series manually" }));
    const form = await screen.findByRole("form", { name: "Add a series manually" });
    expect(within(form).getByLabelText("Type")).toHaveValue("series");
  });

  it("is not offered for books or movies", async () => {
    mockApi({ ...auth, "GET /api/search": ok(noResults) });
    renderApp("/read/search?q=Dune&type=book");
    await screen.findByRole("button", { name: "Add a book manually" });
    expect(screen.queryByRole("button", { name: "Add a series manually" })).not.toBeInTheDocument();
  });

  it("is not offered for a movie search on Watch", async () => {
    mockApi({ ...auth, "GET /api/search": ok(noResults) });
    renderApp("/watch/search?q=Inception&type=movie");
    await screen.findByLabelText("Search for a title");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add a series manually" })).not.toBeInTheDocument());
  });
});

describe("adding a series by hand", () => {
  async function openForm(extra: Record<string, Mocked | ((req: Request) => Mocked)>) {
    const api = mockApi({ ...auth, "GET /api/search": ok(noResults), ...extra });
    renderApp("/watch/search?q=Sample%20Series&type=anime");
    await userEvent.click(await screen.findByRole("button", { name: "Add a series manually" }));
    const form = await screen.findByRole("form", { name: "Add a series manually" });
    return { api, form };
  }

  it("refuses a bad season line with a field error and sends nothing", async () => {
    const { api, form } = await openForm({});
    await userEvent.type(within(form).getByLabelText("Seasons"), "1: 8{enter}Arc 2: 21");
    await userEvent.click(within(form).getByRole("button", { name: "Add series" }));
    const seasons = within(form).getByLabelText("Seasons");
    expect(await within(form).findByText(/Line 2 must be a season number/)).toBeInTheDocument();
    expect(seasons).toHaveAttribute("aria-invalid", "true");
    expect(seasons).toHaveAttribute("aria-describedby", expect.stringContaining("ms-seasons-error"));
    expect(api.calls.some((c) => c.key === "POST /api/media/manual/series")).toBe(false);
  });

  it("asks for a title before anything is sent", async () => {
    const { api, form } = await openForm({});
    await userEvent.clear(within(form).getByLabelText(/Title/));
    await userEvent.click(within(form).getByRole("button", { name: "Add series" }));
    expect(await within(form).findByText("A series needs a title.")).toBeInTheDocument();
    expect(api.calls.some((c) => c.key === "POST /api/media/manual/series")).toBe(false);
  });

  it("submits the seasons, then opens the new series with a confirmation", async () => {
    const { api, form } = await openForm({
      "POST /api/media/manual/series": created(42, ["The cover could not be saved (404); the series was created without it"]),
      "GET /api/media/42": ok(manualSeries()),
    });
    await userEvent.type(within(form).getByLabelText("Seasons"), "1: 8{enter}2: 21{enter}3: 10");
    await userEvent.click(within(form).getByRole("button", { name: "Add series" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Sample Series" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Series added. Add it to your library to track its episodes.");
    expect(screen.getByText(/the series was created without it/)).toBeInTheDocument();
    const post = api.calls.find((c) => c.key === "POST /api/media/manual/series");
    expect(post?.body).toMatchObject({
      media_type: "anime",
      title: "Sample Series",
      release_status: "releasing",
      announced_total: null,
      seasons: [
        { number: 1, episodes: 8 },
        { number: 2, episodes: 21 },
        { number: 3, episodes: 10 },
      ],
    });
  });

  it("offers the existing series when the title and type are already known", async () => {
    const { form } = await openForm({ "POST /api/media/manual/series": duplicate(7) });
    await userEvent.click(within(form).getByRole("button", { name: "Add series" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("A series of this type with this title is already in LumTracker");
    expect(within(alert).getByRole("link", { name: "Open the existing entry" })).toHaveAttribute("href", "/watch/media/7");
  });

  it("shows the form full-screen on a phone", async () => {
    mockViewport({ narrow: true, touch: true });
    mockApi({ ...auth, "GET /api/search": ok(noResults) });
    renderApp("/watch/search?q=Sample%20Series&type=anime");
    await userEvent.click(await screen.findByRole("button", { name: "Add a series manually" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a series manually" });
    expect(within(dialog).getByLabelText(/Title/)).toHaveValue("Sample Series");
  });
});
