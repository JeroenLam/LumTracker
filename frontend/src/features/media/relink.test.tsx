import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const ok = (body: unknown): Mocked => ({ status: 200, body });

const summary = (id: number, title: string) => ({
  id,
  media_type: "anime",
  format: "tv",
  title,
  release_status: "finished",
  unit_count: 3,
  volume_count: null,
  cover_url: null,
  genres: [],
});

const media = (id: number, title: string, entryId: number | null) => ({
  id,
  media_type: "anime",
  format: "tv",
  release_status: "finished",
  title,
  description: null,
  start_date: null,
  end_date: null,
  season: null,
  season_year: null,
  unit_count: 3,
  volume_count: null,
  unit_duration_minutes: 24,
  country_of_origin: null,
  is_adult: false,
  average_score: null,
  metadata_refreshed_at: null,
  units_refreshed_at: null,
  titles: [],
  genres: [],
  tags: [],
  credits: [],
  images: [],
  external_ids: [],
  units: [],
  relations: [],
  library_entry_id: entryId,
});

const entry = (mediaId: number, title: string) => ({
  id: 7,
  status: "current",
  progress: 2,
  progress_volumes: null,
  score: 85,
  notes: null,
  repeat_count: 0,
  started_on: null,
  completed_on: null,
  created_at: "2024-01-01T00:00:00Z",
  updated_at: "2024-01-02T00:00:00Z",
  completed_unit_ids: [],
  media: summary(mediaId, title),
});

const hit = {
  title: "Right Show",
  media_type: "anime",
  year: 2020,
  format: "tv",
  cover_url: null,
  description: null,
  media_id: null,
  in_library: false,
  library_entry_id: null,
  sources: [{ provider: "anilist", external_id: "9", url: null }],
};

const report = (over: Record<string, unknown> = {}) => ({
  dry_run: true,
  requires_merge: false,
  merged: false,
  source_media_id: 5,
  target: summary(6, "Right Show"),
  target_entry_id: null,
  units_mapped: 2,
  unmapped_units: [],
  progress_before: 2,
  progress_after: 2,
  progress_clamped: false,
  entry: null,
  ...over,
});

function tables(preview: Record<string, unknown>) {
  return {
    ...auth,
    "GET /api/media/5": ok(media(5, "Wrong Show", 7)),
    "GET /api/media/6": ok(media(6, "Right Show", 7)),
    "GET /api/library/7": ok(entry(5, "Wrong Show")),
    "GET /api/search": ok({ results: [hit], providers: [] }),
    "POST /api/library/7/relink": ok(preview),
  };
}

describe("wrong match fixer", () => {
  it("searches, previews, warns about unmappable units and re-links", async () => {
    const preview = report({
      unmapped_units: [{ kind: "episode", season_number: 0, number: 3, title: null }],
      progress_clamped: true,
      progress_after: 1,
    });
    const { calls } = mockApi({
      ...tables(preview),
    });
    renderApp("/watch/media/5");
    await userEvent.click(await screen.findByRole("button", { name: "Wrong match?" }));
    await userEvent.click(await screen.findByRole("button", { name: /Link to Right Show/ }));
    const region = await screen.findByRole("region", { name: "Re-link preview" });
    expect(region).toHaveTextContent("2 watched/read episodes carry over");
    expect(region).toHaveTextContent("no match");
    expect(region).toHaveTextContent("#3");
    expect(calls.find((c) => c.key === "POST /api/library/7/relink")?.body).toEqual({
      provider: "anilist",
      external_id: "9",
      media_type: "anime",
      merge: false,
      dry_run: true,
    });
  });

  it("asks for a merge when the target is already tracked", async () => {
    const { calls } = mockApi(tables(report({ requires_merge: true, target_entry_id: 9 })));
    renderApp("/watch/media/5");
    await userEvent.click(await screen.findByRole("button", { name: "Wrong match?" }));
    await userEvent.click(await screen.findByRole("button", { name: /Link to Right Show/ }));
    expect(await screen.findByText(/will be merged/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Merge and re-link" }));
    await waitFor(() => expect(calls.filter((c) => c.key === "POST /api/library/7/relink")).toHaveLength(2));
    expect(calls.filter((c) => c.key === "POST /api/library/7/relink")[1]?.body).toMatchObject({ merge: true });
    expect(await screen.findByRole("heading", { level: 1, name: "Right Show" })).toBeInTheDocument();
  });

  it("shows server errors and lets the user cancel", async () => {
    mockApi({
      ...tables(report()),
      "POST /api/library/7/relink": { status: 400, body: { error: { code: "x", message: "Nope" } } },
    });
    renderApp("/watch/media/5");
    await userEvent.click(await screen.findByRole("button", { name: "Wrong match?" }));
    await userEvent.click(await screen.findByRole("button", { name: /Link to Right Show/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Nope");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("region", { name: "Fix wrong match" })).not.toBeInTheDocument();
  });
});
