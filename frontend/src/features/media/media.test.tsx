import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";
import { groupUnits } from "./units";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

function unit(id: number, number: number, over: Record<string, unknown> = {}) {
  return {
    id,
    kind: "episode",
    season_number: 0,
    number,
    title: `Ep title ${number}`,
    released_at: "2020-01-01T00:00:00Z",
    duration_minutes: 24,
    ...over,
  };
}

function media(over: Record<string, unknown> = {}) {
  return {
    id: 5,
    media_type: "anime",
    format: "tv",
    release_status: "finished",
    title: "Frieren",
    original_title: "Sousou no Frieren",
    description: "An elf travels.",
    start_date: "2023-09-29",
    end_date: null,
    season: "FALL",
    season_year: 2023,
    unit_count: 3,
    latest_chapter: null,
    latest_chapter_source: null,
    latest_chapter_at: null,
    volume_count: null,
    unit_duration_minutes: 24,
    country_of_origin: "JP",
    is_adult: false,
    average_score: 90,
    metadata_refreshed_at: null,
    units_refreshed_at: null,
    titles: [
      { kind: "romaji", title: "Frieren", language: "ja" },
      { kind: "english", title: "Frieren: Beyond Journey's End", language: "en" },
    ],
    genres: ["Adventure"],
    tags: [{ name: "Elf", category: null, rank: 90, is_adult: false }],
    credits: [{ name: "Madhouse", kind: "company", role: "studio", is_main: true }],
    images: [{ kind: "cover", url: "https://img/c.jpg", width: null, height: null }],
    external_ids: [{ provider: "anilist", external_id: "154587", url: "https://anilist.co/anime/154587" }],
    units: [unit(11, 1), unit(12, 2), unit(13, 3)],
    relations: [{ relation_type: "sequel", media: { id: 9, media_type: "anime", format: null, title: "Frieren S2", release_status: "releasing", unit_count: null, volume_count: null, cover_url: null, genres: [] } }],
    library_entry_id: null,
    ...over,
  };
}

function entry(over: Record<string, unknown> = {}) {
  return {
    id: 7,
    status: "current",
    progress: 1,
    progress_volumes: null,
    score: 85,
    notes: "good",
    repeat_count: 0,
    started_on: "2024-01-01",
    completed_on: null,
    created_at: "2024-01-01T00:00:00Z",
    updated_at: "2024-01-02T00:00:00Z",
    completed_unit_ids: [11],
    media: { id: 5, media_type: "anime", format: "tv", title: "Frieren", original_title: "Frieren", release_status: "finished", unit_count: 3, volume_count: null, cover_url: null, genres: [] },
    ...over,
  };
}

const ok = (body: unknown): Mocked => ({ status: 200, body });
const tracked = { "GET /api/media/5": ok(media({ library_entry_id: 7 })), "GET /api/library/7": ok(entry()) };

describe("media detail page", () => {
  it("renders metadata, aliases, credits, sources and relations", async () => {
    mockApi({ ...auth, "GET /api/media/5": ok(media()) });
    renderApp("/watch/media/5");
    expect(await screen.findByRole("heading", { level: 1, name: "Frieren" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Alternative titles" })).toHaveTextContent("Frieren: Beyond Journey's End");
    expect(screen.getByRole("heading", { name: "Also known as" })).toBeInTheDocument();
    // The stored (original) title is an alias once another title is the displayed one.
    expect(screen.getByRole("list", { name: "Alternative titles" })).toHaveTextContent("Sousou no Frieren");
    expect(screen.getByText("An elf travels.")).toBeInTheDocument();
    expect(screen.getByText("Adventure")).toBeInTheDocument();
    expect(screen.getByText("Madhouse")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "anilist" })).toHaveAttribute("href", "https://anilist.co/anime/154587");
    expect(screen.getByRole("img", { name: "Cover of Frieren" })).toBeInTheDocument();
    expect(screen.getByText("Fall 2023")).toBeInTheDocument();
  });

  it("shows the latest chapter with its source and age for manga", async () => {
    const when = new Date(Date.now() - 2 * 86_400_000).toISOString();
    mockApi({
      ...auth,
      "GET /api/media/5": ok(
        media({
          media_type: "manga",
          unit_count: null,
          latest_chapter: 1123,
          latest_chapter_source: "mangaupdates",
          latest_chapter_at: when,
        }),
      ),
    });
    renderApp("/watch/media/5");
    await screen.findByRole("heading", { level: 1, name: "Frieren" });
    expect(screen.getByText("Latest chapter")).toBeInTheDocument();
    expect(screen.getByText("ch. 1123 (MangaUpdates, 2 days ago)")).toBeInTheDocument();
  });

  it("omits the latest chapter row when none is known", async () => {
    mockApi({ ...auth, "GET /api/media/5": ok(media()) });
    renderApp("/watch/media/5");
    await screen.findByRole("heading", { level: 1, name: "Frieren" });
    expect(screen.queryByText("Latest chapter")).toBeNull();
  });

  it("links relations to the related media page", async () => {
    mockApi({ ...auth, "GET /api/media/5": ok(media()), "GET /api/media/9": ok(media({ id: 9, title: "Frieren S2" })) });
    renderApp("/watch/media/5");
    const link = await screen.findByRole("link", { name: "Frieren S2" });
    expect(link).toHaveAttribute("href", "/watch/media/9");
    await userEvent.click(link);
    expect(await screen.findByRole("heading", { level: 1, name: "Frieren S2" })).toBeInTheDocument();
  });

  it("shows a not-found page on 404", async () => {
    mockApi({ ...auth, "GET /api/media/404": { status: 404, body: { error: { code: "not_found", message: "no" } } } });
    renderApp("/watch/media/404");
    expect(await screen.findByRole("heading", { name: "Not found" })).toBeInTheDocument();
  });

  it("shows other errors inline", async () => {
    mockApi({ ...auth, "GET /api/media/5": { status: 500, body: { error: { code: "x", message: "Boom" } } } });
    renderApp("/watch/media/5");
    expect(await screen.findByRole("alert")).toHaveTextContent("Boom");
  });

  it("adds to the library with the chosen status", async () => {
    const { calls } = mockApi({
      ...auth,
      "GET /api/media/5": ok(media()),
      "POST /api/library": { status: 201, body: entry() },
      "GET /api/library/7": ok(entry()),
    });
    renderApp("/watch/media/5");
    await screen.findByRole("heading", { level: 1 });
    await userEvent.selectOptions(screen.getByLabelText("Status"), "current");
    await userEvent.click(screen.getByRole("button", { name: "Add to library" }));
    await waitFor(() => expect(calls.find((c) => c.key === "POST /api/library")?.body).toEqual({ media_id: 5, status: "current" }));
  });

  it("edits fields and shows 400 errors inline", async () => {
    let fail = true;
    const { calls } = mockApi({
      ...auth,
      ...tracked,
      "PATCH /api/library/7": () =>
        fail
          ? { status: 400, body: { error: { code: "invalid", message: "Progress exceeds unit count" } } }
          : ok(entry({ score: 90 })),
    });
    renderApp("/watch/media/5");
    const progress = await screen.findByLabelText(/Progress/);
    await userEvent.clear(progress);
    await userEvent.type(progress, "9");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Progress exceeds unit count");
    fail = false;
    await userEvent.selectOptions(screen.getByLabelText("Score"), "9");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    const patch = calls.filter((c) => c.key === "PATCH /api/library/7").at(-1)!.body;
    expect(patch).toMatchObject({ status: "current", score: 90, progress: 9, started_on: "2024-01-01", completed_on: null, notes: "good" });
  });

  it("removes the entry after confirmation", async () => {
    const { calls } = mockApi({
      ...auth,
      ...tracked,
      "DELETE /api/library/7": { status: 204 },
    });
    renderApp("/watch/media/5");
    await userEvent.click(await screen.findByRole("button", { name: "Remove from library" }));
    expect(calls.some((c) => c.key === "DELETE /api/library/7")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Yes, remove" }));
    await waitFor(() => expect(calls.some((c) => c.key === "DELETE /api/library/7")).toBe(true));
  });

  it("toggles a unit and un-marks a completed one", async () => {
    const { calls } = mockApi({
      ...auth,
      ...tracked,
      "POST /api/library/7/units": () => ({ status: 200, body: { changed: 1, entry: entry({ completed_unit_ids: [11, 12] }) } }),
    });
    renderApp("/watch/media/5");
    const box = await screen.findByRole("checkbox", { name: "Watched Episode 2" });
    await userEvent.click(box);
    await waitFor(() => expect(calls.find((c) => c.key === "POST /api/library/7/units")?.body).toEqual({ unit_ids: [12], completed: true }));
    await userEvent.click(await screen.findByRole("checkbox", { name: "Unmark Episode 1" }));
    await waitFor(() => expect(calls.filter((c) => c.key === "POST /api/library/7/units").at(-1)?.body).toEqual({ unit_ids: [11], completed: false }));
  });

  it("marks everything up to a unit", async () => {
    const { calls } = mockApi({
      ...auth,
      ...tracked,
      "POST /api/library/7/units": { status: 200, body: { changed: 2, entry: entry({ completed_unit_ids: [11, 12, 13] }) } },
    });
    renderApp("/watch/media/5");
    await userEvent.click(await screen.findByRole("button", { name: "Mark up to Episode 3" }));
    await waitFor(() =>
      expect(calls.find((c) => c.key === "POST /api/library/7/units")?.body).toEqual({ through_number: 3, kind: "episode", completed: true }),
    );
  });

  it("styles unreleased units and disables toggles without an entry", async () => {
    mockApi({ ...auth, "GET /api/media/5": ok(media({ units: [unit(11, 1), unit(12, 2, { released_at: "2999-01-01T00:00:00Z" })] })) });
    renderApp("/watch/media/5");
    const box = await screen.findByRole("checkbox", { name: "Watched Episode 2" });
    expect(box).toBeDisabled();
    expect(box.closest("li")).toHaveAttribute("data-unreleased", "true");
    expect(screen.getByRole("checkbox", { name: "Watched Episode 1" }).closest("li")).not.toHaveAttribute("data-unreleased");
  });

  it("groups units by kind and season and windows long lists", async () => {
    const many = Array.from({ length: 250 }, (_, i) => unit(100 + i, i + 1));
    mockApi({
      ...auth,
      "GET /api/media/5": ok(
        media({ units: [unit(1, 1, { season_number: 2 }), ...many, unit(2, 1, { kind: "volume" })] }),
      ),
    });
    renderApp("/watch/media/5");
    const eps = await screen.findByRole("group", { name: "Specials" });
    expect(within(eps).getAllByRole("checkbox")).toHaveLength(100);
    await userEvent.click(within(eps).getByRole("button", { name: /Show more/ }));
    expect(within(eps).getAllByRole("checkbox")).toHaveLength(200);
    expect(screen.getByRole("group", { name: "Season 2" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Volumes" })).toBeInTheDocument();
  });

  it("says units are unknown when there are none", async () => {
    mockApi({ ...auth, "GET /api/media/5": ok(media({ units: [], unit_count: 12 })) });
    renderApp("/watch/media/5");
    expect(await screen.findByText(/individual entries are not known yet/)).toBeInTheDocument();
  });
});

describe("section order", () => {
  const names = [
    "Genres and tags",
    "Your library",
    "Groups",
    "Units",
    "Description",
    "Also known as",
    "Credits",
    "Sources",
    "Similar works",
    "Related",
  ];
  const groupsApi = { "GET /api/groups": ok({ items: [] }) };
  const similar = {
    "GET /api/media/5/franchise": ok({ parts: [] }),
  };

  function expectOrder(present: string[]) {
    const heads = present.map((n) => screen.getByRole("heading", { level: 2, name: n }));
    for (let i = 1; i < heads.length; i++) {
      expect(heads[i - 1]!.compareDocumentPosition(heads[i]!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
  }

  it("lists tags, library, groups, units, description, aliases, credits, sources in that order", async () => {
    mockApi({ ...auth, ...groupsApi, ...similar, ...tracked });
    renderApp("/watch/media/5");
    await screen.findByRole("heading", { level: 2, name: "Groups" });
    const present = names.filter((n) => screen.queryByRole("heading", { level: 2, name: n }));
    expect(present).toEqual(["Genres and tags", "Your library", "Groups", "Units", "Description", "Also known as", "Credits", "Sources", "Related"]);
    expectOrder(present);
    // The header still carries the title and facts, before the tag row.
    const h1 = screen.getByRole("heading", { level: 1, name: "Frieren" });
    expect(h1.compareDocumentPosition(screen.getByRole("heading", { name: "Genres and tags" })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText("Fall 2023")).toBeInTheDocument();
  });

  it("omits Units without units and the tag row without tags or genres", async () => {
    mockApi({
      ...auth,
      ...groupsApi,
      ...similar,
      "GET /api/media/5": ok(media({ library_entry_id: 7, units: [], unit_count: null, genres: [], tags: [] })),
      "GET /api/library/7": ok(entry()),
    });
    renderApp("/watch/media/5");
    await screen.findByRole("heading", { level: 2, name: "Groups" });
    expect(screen.queryByRole("heading", { name: "Genres and tags" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Units" })).not.toBeInTheDocument();
    expectOrder(["Your library", "Groups", "Description", "Also known as", "Credits", "Sources"]);
  });
});

describe("groupUnits", () => {
  it("orders kinds, then seasons, then numbers", () => {
    const g = groupUnits([
      unit(1, 2, { kind: "volume" }),
      unit(2, 5, { season_number: 2 }),
      unit(3, 2),
      unit(4, 1),
    ] as never);
    expect(g.map((x) => x.key)).toEqual(["episode:0", "episode:2", "volume:0"]);
    expect(g[0]!.units.map((u) => u.number)).toEqual([1, 2]);
  });
});

describe("movies and series", () => {
  const movieMedia = (over: Record<string, unknown> = {}) =>
    media({
      media_type: "movie",
      title: "The Matrix",
      unit_count: 1,
      units: [unit(21, 1, { kind: "movie", title: "The Matrix" })],
      images: [{ kind: "poster", url: "https://img/p.jpg", width: 500, height: null }],
      ...over,
    });
  const movieEntry = (over: Record<string, unknown> = {}) =>
    entry({ progress: 0, status: "planning", completed_unit_ids: [], media: { ...entry().media, media_type: "movie", unit_count: 1 }, ...over });

  it("shows a movie as a single watched toggle without progress counters", async () => {
    const { calls } = mockApi({
      ...auth,
      "GET /api/media/5": ok(movieMedia({ library_entry_id: 7 })),
      "GET /api/library/7": ok(movieEntry()),
      "POST /api/library/7/units": { status: 200, body: { changed: 1, entry: movieEntry({ progress: 1, completed_unit_ids: [21] }) } },
    });
    renderApp("/watch/media/5");
    expect(await screen.findByRole("group", { name: "Movie" })).toBeInTheDocument();
    expect(screen.queryByText(/Progress \(/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Mark up to/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: "Watched Movie 1" }));
    await waitFor(() => expect(calls.find((c) => c.key === "POST /api/library/7/units")?.body).toEqual({ unit_ids: [21], completed: true }));
  });

  it("saves the Watched checkbox of the library panel as progress 1", async () => {
    const { calls } = mockApi({
      ...auth,
      "GET /api/media/5": ok(movieMedia({ library_entry_id: 7 })),
      "GET /api/library/7": ok(movieEntry()),
      "PATCH /api/library/7": ok(movieEntry({ progress: 1 })),
    });
    renderApp("/watch/media/5");
    const box = await screen.findByRole("checkbox", { name: "Watched" });
    expect(box).not.toBeChecked();
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.key === "PATCH /api/library/7")?.body).toMatchObject({ progress: 1 }));
  });

  it("marks up to an episode across earlier seasons of a series", async () => {
    const eps = [
      unit(31, 1, { season_number: 1 }),
      unit(32, 2, { season_number: 1 }),
      unit(41, 1, { season_number: 2 }),
      unit(42, 2, { season_number: 2 }),
      unit(43, 3, { season_number: 2 }),
    ];
    const { calls } = mockApi({
      ...auth,
      "GET /api/media/5": ok(media({ media_type: "series", unit_count: null, units: eps, library_entry_id: 7 })),
      "GET /api/library/7": ok(entry({ completed_unit_ids: [] })),
      "POST /api/library/7/units": { status: 200, body: { changed: 4, entry: entry({ completed_unit_ids: [] }) } },
    });
    renderApp("/watch/media/5");
    const season2 = await screen.findByRole("group", { name: "Season 2" });
    await userEvent.click(within(season2).getAllByRole("button", { name: "Mark up to S02E02" })[0]!);
    await waitFor(() =>
      expect(calls.find((c) => c.key === "POST /api/library/7/units")?.body).toEqual({ unit_ids: [31, 32, 41, 42], completed: true }),
    );
  });
});

describe("series seasons", () => {
  const dated = (id: number, season: number, number: number, year = 2020) =>
    unit(id, number, { season_number: season, released_at: `${year}-03-0${number}T00:00:00Z` });
  const eps = [
    unit(90, 1, { season_number: 0, released_at: "2019-12-01T00:00:00Z" }),
    dated(31, 1, 1, 2017),
    dated(32, 1, 2, 2017),
    dated(41, 2, 1),
    dated(42, 2, 2),
    dated(43, 2, 3),
  ];
  const series = (over: Record<string, unknown> = {}) =>
    media({ media_type: "series", unit_count: null, units: eps, library_entry_id: 7, ...over });
  const seriesEntry = (over: Record<string, unknown> = {}) =>
    entry({ completed_unit_ids: [31], season_scores: [], ...over });

  it("groups episodes under season headings with year, count and progress", async () => {
    mockApi({ ...auth, "GET /api/media/5": ok(series()), "GET /api/library/7": ok(seriesEntry()) });
    renderApp("/watch/media/5");
    const s1 = await screen.findByRole("group", { name: "Season 1" });
    expect(await within(s1).findByText("1 / 2")).toBeInTheDocument();
    expect(within(s1).getByText("2017 · 2 episodes")).toBeInTheDocument();
    expect(within(s1).getByRole("progressbar", { name: "Season 1 progress" })).toHaveAttribute("aria-valuenow", "1");
    const s2 = screen.getByRole("group", { name: "Season 2" });
    expect(within(s2).getByText("2020 · 3 episodes")).toBeInTheDocument();
    expect(within(s2).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "0");
    expect(within(s2).getByRole("progressbar")).toHaveAttribute("aria-valuemax", "3");
    expect(screen.getByRole("group", { name: "Specials" })).toBeInTheDocument();
    // Season-aware unit labels.
    expect(within(s2).getByRole("checkbox", { name: "Watched S02E03" })).toBeInTheDocument();
    expect(within(s2).getByText("S02E03")).toBeInTheDocument();
  });

  it("collapses a season and jumps from the season bar", async () => {
    mockApi({ ...auth, "GET /api/media/5": ok(series()), "GET /api/library/7": ok(seriesEntry()) });
    renderApp("/watch/media/5");
    const s2 = await screen.findByRole("group", { name: "Season 2" });
    await userEvent.click(within(s2).getByRole("button", { name: "Collapse Season 2" }));
    expect(within(s2).queryAllByRole("checkbox")).toHaveLength(0);
    expect(within(s2).getByRole("button", { name: "Expand Season 2" })).toHaveAttribute("aria-expanded", "false");
    const bar = screen.getByRole("navigation", { name: "Seasons" });
    await userEvent.click(within(bar).getByRole("button", { name: "Go to Season 2" }));
    expect(within(s2).getAllByRole("checkbox")).toHaveLength(3);
  });

  it("only opens the current season of a long series by default", async () => {
    const many = [
      unit(299, 1, { season_number: 0 }),
      ...Array.from({ length: 5 }, (_, i) => unit(200 + i, 1, { season_number: i + 1 })),
    ];
    mockApi({
      ...auth,
      "GET /api/media/5": ok(series({ units: many })),
      "GET /api/library/7": ok(seriesEntry({ completed_unit_ids: [200, 201] })),
    });
    renderApp("/watch/media/5");
    const s3 = await screen.findByRole("group", { name: "Season 3" });
    await waitFor(() => expect(within(s3).queryAllByRole("checkbox")).toHaveLength(1));
    expect(within(screen.getByRole("group", { name: "Season 1" })).queryAllByRole("checkbox")).toHaveLength(0);
    expect(within(screen.getByRole("group", { name: "Specials" })).queryAllByRole("checkbox")).toHaveLength(0);
    expect(within(screen.getByRole("group", { name: "Season 5" })).queryAllByRole("checkbox")).toHaveLength(0);
  });

  it("marks a whole season watched, and unwatched once complete", async () => {
    const { calls } = mockApi({
      ...auth,
      "GET /api/media/5": ok(series()),
      "GET /api/library/7": ok(seriesEntry({ completed_unit_ids: [41, 42, 43] })),
      "POST /api/library/7/units": { status: 200, body: { changed: 1, entry: seriesEntry({ completed_unit_ids: [41, 42, 43] }) } },
    });
    renderApp("/watch/media/5");
    const s1 = await screen.findByRole("group", { name: "Season 1" });
    await within(s1).findByText("0 / 2");
    await userEvent.click(within(s1).getByRole("button", { name: "Mark Season 1 watched" }));
    await waitFor(() =>
      expect(calls.find((c) => c.key === "POST /api/library/7/units")?.body).toEqual({ unit_ids: [31, 32], completed: true }),
    );
    const s2 = screen.getByRole("group", { name: "Season 2" });
    await userEvent.click(await within(s2).findByRole("button", { name: "Mark Season 2 unwatched" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.key === "POST /api/library/7/units").at(-1)?.body).toEqual({ unit_ids: [41, 42, 43], completed: false }),
    );
  });

  it("shows and edits the score of one season, and clears it", async () => {
    const { calls } = mockApi({
      ...auth,
      "GET /api/media/5": ok(series()),
      "GET /api/library/7": ok(seriesEntry({ season_scores: [{ season_number: 1, score: 85 }] })),
      "PUT /api/library/7/seasons/2/score": {
        status: 200,
        body: seriesEntry({ season_scores: [{ season_number: 1, score: 85 }, { season_number: 2, score: 75 }] }),
      },
      "DELETE /api/library/7/seasons/1/score": { status: 204, body: null },
    });
    renderApp("/watch/media/5");
    const s1 = await screen.findByRole("group", { name: "Season 1" });
    const s2 = screen.getByRole("group", { name: "Season 2" });
    await waitFor(() => expect(within(s1).getByRole("combobox", { name: "Score for Season 1" })).toHaveValue("8.5"));
    expect(within(s2).getByRole("combobox", { name: "Score for Season 2" })).toHaveValue("");
    await userEvent.selectOptions(within(s2).getByRole("combobox", { name: "Score for Season 2" }), "7.5");
    await waitFor(() => expect(calls.find((c) => c.key === "PUT /api/library/7/seasons/2/score")?.body).toEqual({ score: 75 }));
    await waitFor(() => expect(within(s2).getByRole("combobox", { name: "Score for Season 2" })).toHaveValue("7.5"));
    await userEvent.selectOptions(within(s1).getByRole("combobox", { name: "Score for Season 1" }), "");
    await waitFor(() => expect(calls.some((c) => c.key === "DELETE /api/library/7/seasons/1/score")).toBe(true));
  });

  it("keeps plain anime episode lists ungrouped by season", async () => {
    mockApi({ ...auth, "GET /api/media/5": ok(media({ library_entry_id: 7 })), "GET /api/library/7": ok(entry()) });
    renderApp("/watch/media/5");
    const group = await screen.findByRole("group", { name: "Episodes" });
    expect(within(group).queryByRole("progressbar")).toBeNull();
    expect(screen.queryByRole("navigation", { name: "Seasons" })).toBeNull();
  });
});
