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
  return { id, kind: "episode", season_number: season, number, title: null, released_at: null, duration_minutes: null };
}

/** A sample series as the server answers it: three seasons with 8, 21 and 10 episodes out. */
function sampleSeries(over: Record<string, unknown> = {}) {
  const episodes = [
    ...Array.from({ length: 8 }, (_, i) => unit(100 + i, 1, i + 1)),
    ...Array.from({ length: 21 }, (_, i) => unit(200 + i, 2, i + 1)),
    ...Array.from({ length: 10 }, (_, i) => unit(300 + i, 3, i + 1)),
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
    source: "manual",
    titles: [],
    genres: [],
    tags: [],
    credits: [],
    images: [],
    external_ids: [],
    units: episodes,
    relations: [],
    library_entry_id: null,
    ...over,
  };
}

const patchKey = "PATCH /api/media/42/manual-series";

describe("episodes panel", () => {
  it("shows for a hand-made anime or series", async () => {
    mockApi({ ...auth, "GET /api/media/42": ok(sampleSeries()) });
    renderApp("/watch/media/42");
    const panel = await screen.findByRole("region", { name: "Episodes" });
    expect(within(panel).getByLabelText("Season 2 episodes out")).toHaveValue("21");
    expect(within(panel).getByText("Now 21.")).toBeInTheDocument();
    expect(within(panel).getByText(/Counts only go up/)).toBeInTheDocument();
  });

  it("is not shown for a series a provider supplies", async () => {
    mockApi({ ...auth, "GET /api/media/42": ok(sampleSeries({ source: null, external_ids: [{ provider: "anilist", external_id: "1", url: null }] })) });
    renderApp("/watch/media/42");
    await screen.findByRole("heading", { level: 1, name: "Sample Series" });
    expect(screen.queryByRole("region", { name: "Episodes" })).not.toBeInTheDocument();
  });

  it("sends only the season that changed", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/media/42": ok(sampleSeries()),
      [patchKey]: ok(sampleSeries({ units: [...sampleSeries().units, unit(999, 2, 22)] })),
    });
    renderApp("/watch/media/42");
    const panel = await screen.findByRole("region", { name: "Episodes" });
    await userEvent.clear(within(panel).getByLabelText("Season 2 episodes out"));
    await userEvent.type(within(panel).getByLabelText("Season 2 episodes out"), "22");
    await userEvent.click(within(panel).getByRole("button", { name: "Save episodes" }));

    expect(await within(panel).findByRole("status")).toHaveTextContent("Saved.");
    const patch = api.calls.find((c) => c.key === patchKey);
    expect(patch?.body).toEqual({ seasons: [{ number: 2, episodes: 22 }] });
    expect(within(panel).getByText("Now 22.")).toBeInTheDocument();
  });

  it("sends the announced total and status only when they change", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/media/42": ok(sampleSeries({ unit_count: 40 })),
      [patchKey]: ok(sampleSeries({ unit_count: null, release_status: "hiatus" })),
    });
    renderApp("/watch/media/42");
    const panel = await screen.findByRole("region", { name: "Episodes" });
    await userEvent.clear(within(panel).getByLabelText("Announced total"));
    await userEvent.selectOptions(within(panel).getByLabelText("Status"), "hiatus");
    await userEvent.click(within(panel).getByRole("button", { name: "Save episodes" }));

    await within(panel).findByRole("status");
    expect(api.calls.find((c) => c.key === patchKey)?.body).toEqual({ announced_total: null, release_status: "hiatus" });
  });

  it("says nothing changed and sends nothing when the values are as they were", async () => {
    const api = mockApi({ ...auth, "GET /api/media/42": ok(sampleSeries()) });
    renderApp("/watch/media/42");
    const panel = await screen.findByRole("region", { name: "Episodes" });
    await userEvent.click(within(panel).getByRole("button", { name: "Save episodes" }));
    expect(await within(panel).findByRole("status")).toHaveTextContent("Nothing has changed.");
    expect(api.calls.some((c) => c.key === patchKey)).toBe(false);
  });

  it("shows the field error for a blank season and sends nothing", async () => {
    const api = mockApi({ ...auth, "GET /api/media/42": ok(sampleSeries()) });
    renderApp("/watch/media/42");
    const panel = await screen.findByRole("region", { name: "Episodes" });
    const field = within(panel).getByLabelText("Season 1 episodes out");
    await userEvent.clear(field);
    await userEvent.click(within(panel).getByRole("button", { name: "Save episodes" }));
    expect(await within(panel).findByText("Season 1: enter the episodes out, from 1 to 2000.")).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveAttribute("aria-describedby", expect.stringContaining("ep-season-1-error"));
    expect(api.calls.some((c) => c.key === patchKey)).toBe(false);
  });

  it("shows the server's message when a count would go down", async () => {
    mockApi({
      ...auth,
      "GET /api/media/42": ok(sampleSeries()),
      [patchKey]: { status: 422, body: { detail: "Episodes cannot be removed" } },
    });
    renderApp("/watch/media/42");
    const panel = await screen.findByRole("region", { name: "Episodes" });
    await userEvent.clear(within(panel).getByLabelText("Season 2 episodes out"));
    await userEvent.type(within(panel).getByLabelText("Season 2 episodes out"), "5");
    await userEvent.click(within(panel).getByRole("button", { name: "Save episodes" }));
    expect(await within(panel).findByRole("alert")).toHaveTextContent("Episodes cannot be removed");
  });

  it("adds a season that is not listed yet", async () => {
    const api = mockApi({ ...auth, "GET /api/media/42": ok(sampleSeries()), [patchKey]: ok(sampleSeries()) });
    renderApp("/watch/media/42");
    const panel = await screen.findByRole("region", { name: "Episodes" });
    await userEvent.type(within(panel).getByLabelText("Season number"), "4");
    await userEvent.type(within(panel).getByLabelText("Episodes out"), "5");
    await userEvent.click(within(panel).getByRole("button", { name: "Save episodes" }));
    await within(panel).findByRole("status");
    expect(api.calls.find((c) => c.key === patchKey)?.body).toEqual({ seasons: [{ number: 4, episodes: 5 }] });
  });

  it("refuses a new season that is already listed", async () => {
    const api = mockApi({ ...auth, "GET /api/media/42": ok(sampleSeries()) });
    renderApp("/watch/media/42");
    const panel = await screen.findByRole("region", { name: "Episodes" });
    await userEvent.type(within(panel).getByLabelText("Season number"), "2");
    await userEvent.type(within(panel).getByLabelText("Episodes out"), "5");
    await userEvent.click(within(panel).getByRole("button", { name: "Save episodes" }));
    expect(await within(panel).findByText(/Season 2 is already listed above/)).toBeInTheDocument();
    expect(api.calls.some((c) => c.key === patchKey)).toBe(false);
  });

  it("sends a rename without changing the episodes of that season", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/media/42": ok(sampleSeries()),
      [patchKey]: ok(sampleSeries({ season_names: { "2": "Sample Arc" } })),
    });
    renderApp("/watch/media/42");
    const panel = await screen.findByRole("region", { name: "Episodes" });
    await userEvent.type(within(panel).getByLabelText("Season 2 name"), "Sample Arc");
    await userEvent.click(within(panel).getByRole("button", { name: "Save episodes" }));

    expect(await within(panel).findByRole("status")).toHaveTextContent("Saved.");
    expect(api.calls.find((c) => c.key === patchKey)?.body).toEqual({
      seasons: [{ number: 2, episodes: 21, name: "Sample Arc" }],
    });
  });

  it("labels a named season by its name and clears a name that is blanked", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/media/42": ok(sampleSeries({ season_names: { "1": "First Season Name" } })),
      [patchKey]: ok(sampleSeries()),
    });
    renderApp("/watch/media/42");
    const panel = await screen.findByRole("region", { name: "Episodes" });
    expect(within(panel).getByLabelText("1 First Season Name episodes out")).toHaveValue("8");
    expect(within(panel).getByLabelText("Season 2 episodes out")).toHaveValue("21");

    await userEvent.clear(within(panel).getByLabelText("Season 1 name"));
    await userEvent.click(within(panel).getByRole("button", { name: "Save episodes" }));
    await within(panel).findByRole("status");
    expect(api.calls.find((c) => c.key === patchKey)?.body).toEqual({
      seasons: [{ number: 1, episodes: 8, name: null }],
    });
  });

  it("adds a season with a name", async () => {
    const api = mockApi({ ...auth, "GET /api/media/42": ok(sampleSeries()), [patchKey]: ok(sampleSeries()) });
    renderApp("/watch/media/42");
    const panel = await screen.findByRole("region", { name: "Episodes" });
    await userEvent.type(within(panel).getByLabelText("Season number"), "4");
    await userEvent.type(within(panel).getByLabelText("Episodes out"), "5");
    await userEvent.type(within(panel).getByLabelText("Season name"), "Sample Arc Four");
    await userEvent.click(within(panel).getByRole("button", { name: "Save episodes" }));
    await within(panel).findByRole("status");
    expect(api.calls.find((c) => c.key === patchKey)?.body).toEqual({
      seasons: [{ number: 4, episodes: 5, name: "Sample Arc Four" }],
    });
  });
});
