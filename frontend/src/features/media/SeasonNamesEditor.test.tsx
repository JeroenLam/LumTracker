import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";

const auth = {
  "GET /api/auth/status": status({ authenticated: true, user }),
  "GET /api/me/preferences": { status: 200, body: { title_language: "english", ui_mode: "auto" } } as Mocked,
  "GET /api/groups": { status: 200, body: { items: [] } } as Mocked,
};
const ok = (body: unknown): Mocked => ({ status: 200, body });

function unit(id: number, season: number, number: number) {
  return { id, kind: "episode", season_number: season, number, title: null, released_at: "2012-01-01T00:00:00Z", duration_minutes: null };
}

/** A provider anime (not hand-made) with three seasons, as `GET /api/media/:id` answers it. */
function providerSeries(over: Record<string, unknown> = {}) {
  const units = [
    ...Array.from({ length: 2 }, (_, i) => unit(100 + i, 1, i + 1)),
    ...Array.from({ length: 3 }, (_, i) => unit(200 + i, 2, i + 1)),
    ...Array.from({ length: 4 }, (_, i) => unit(300 + i, 3, i + 1)),
  ];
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
    source: null,
    titles: [],
    genres: [],
    tags: [],
    credits: [],
    images: [],
    external_ids: [{ provider: "anilist", external_id: "1", url: null }],
    units,
    relations: [],
    library_entry_id: null,
    season_names: {},
    ...over,
  };
}

const putKey = "PUT /api/media/42/season-names";

describe("season names editor", () => {
  it("has a name field for each season of a provider anime, and shows the names on the page", async () => {
    mockApi({
      ...auth,
      "GET /api/media/42": ok(providerSeries({ season_names: { "2": "Sample Arc Two" } })),
    });
    renderApp("/watch/media/42");
    const editor = await screen.findByRole("form", { name: "Season names" });
    expect(within(editor).getByLabelText("Season 1 name")).toHaveValue("");
    expect(within(editor).getByLabelText("Season 2 name")).toHaveValue("Sample Arc Two");
    expect(within(editor).getByLabelText("Season 3 name")).toHaveValue("");
    expect(await screen.findByRole("group", { name: "2 Sample Arc Two" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Season 1" })).toBeInTheDocument();
  });

  it("sends only the changed names, with a blank name as null, and no episodes", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/media/42": ok(providerSeries({ season_names: { "2": "Sample Arc Two" } })),
      [putKey]: ok(providerSeries({ season_names: { "1": "First Season Name" } })),
    });
    renderApp("/watch/media/42");
    const editor = await screen.findByRole("form", { name: "Season names" });
    await userEvent.type(within(editor).getByLabelText("Season 1 name"), "First Season Name");
    await userEvent.clear(within(editor).getByLabelText("Season 2 name"));
    await userEvent.click(within(editor).getByRole("button", { name: "Save season names" }));

    expect(await within(editor).findByRole("status")).toHaveTextContent("Saved.");
    expect(api.calls.find((c) => c.key === putKey)?.body).toEqual({
      seasons: [
        { number: 1, name: "First Season Name" },
        { number: 2, name: null },
      ],
    });
  });

  it("says nothing changed and sends nothing when no name was edited", async () => {
    const api = mockApi({ ...auth, "GET /api/media/42": ok(providerSeries()) });
    renderApp("/watch/media/42");
    const editor = await screen.findByRole("form", { name: "Season names" });
    await userEvent.click(within(editor).getByRole("button", { name: "Save season names" }));
    expect(await within(editor).findByRole("status")).toHaveTextContent("Nothing has changed.");
    expect(api.calls.some((c) => c.key === putKey)).toBe(false);
  });

  it("is not shown for a media type other than anime or series", async () => {
    mockApi({ ...auth, "GET /api/media/42": ok(providerSeries({ media_type: "movie" })) });
    renderApp("/watch/media/42");
    await screen.findByRole("heading", { level: 1, name: "Sample Series" });
    expect(screen.queryByRole("form", { name: "Season names" })).not.toBeInTheDocument();
  });
});
