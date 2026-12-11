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
    renderApp("/media/5");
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

  it("links relations to the related media page", async () => {
    mockApi({ ...auth, "GET /api/media/5": ok(media()), "GET /api/media/9": ok(media({ id: 9, title: "Frieren S2" })) });
    renderApp("/media/5");
    const link = await screen.findByRole("link", { name: "Frieren S2" });
    expect(link).toHaveAttribute("href", "/media/9");
    await userEvent.click(link);
    expect(await screen.findByRole("heading", { level: 1, name: "Frieren S2" })).toBeInTheDocument();
  });

  it("shows a not-found page on 404", async () => {
    mockApi({ ...auth, "GET /api/media/404": { status: 404, body: { error: { code: "not_found", message: "no" } } } });
    renderApp("/media/404");
    expect(await screen.findByRole("heading", { name: "Not found" })).toBeInTheDocument();
  });

  it("shows other errors inline", async () => {
    mockApi({ ...auth, "GET /api/media/5": { status: 500, body: { error: { code: "x", message: "Boom" } } } });
    renderApp("/media/5");
    expect(await screen.findByRole("alert")).toHaveTextContent("Boom");
  });

  it("adds to the library with the chosen status", async () => {
    const { calls } = mockApi({
      ...auth,
      "GET /api/media/5": ok(media()),
      "POST /api/library": { status: 201, body: entry() },
      "GET /api/library/7": ok(entry()),
    });
    renderApp("/media/5");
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
    renderApp("/media/5");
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
    renderApp("/media/5");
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
    renderApp("/media/5");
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
    renderApp("/media/5");
    await userEvent.click(await screen.findByRole("button", { name: "Mark up to Episode 3" }));
    await waitFor(() =>
      expect(calls.find((c) => c.key === "POST /api/library/7/units")?.body).toEqual({ through_number: 3, kind: "episode", completed: true }),
    );
  });

  it("styles unreleased units and disables toggles without an entry", async () => {
    mockApi({ ...auth, "GET /api/media/5": ok(media({ units: [unit(11, 1), unit(12, 2, { released_at: "2999-01-01T00:00:00Z" })] })) });
    renderApp("/media/5");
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
    renderApp("/media/5");
    const eps = await screen.findByRole("group", { name: "Episodes" });
    expect(within(eps).getAllByRole("checkbox")).toHaveLength(100);
    await userEvent.click(within(eps).getByRole("button", { name: /Show more/ }));
    expect(within(eps).getAllByRole("checkbox")).toHaveLength(200);
    expect(screen.getByRole("group", { name: "Episodes, season 2" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Volumes" })).toBeInTheDocument();
  });

  it("says units are unknown when there are none", async () => {
    mockApi({ ...auth, "GET /api/media/5": ok(media({ units: [], unit_count: null })) });
    renderApp("/media/5");
    expect(await screen.findByText("No units known yet.")).toBeInTheDocument();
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
    renderApp("/media/5");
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
    renderApp("/media/5");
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
    renderApp("/media/5");
    const season2 = await screen.findByRole("group", { name: "Episodes, season 2" });
    await userEvent.click(within(season2).getAllByRole("button", { name: "Mark up to Episode 2" })[0]!);
    await waitFor(() =>
      expect(calls.find((c) => c.key === "POST /api/library/7/units")?.body).toEqual({ unit_ids: [31, 32, 41, 42], completed: true }),
    );
  });
});
