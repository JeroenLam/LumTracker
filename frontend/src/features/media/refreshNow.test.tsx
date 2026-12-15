import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const ok = (body: unknown): Mocked => ({ status: 200, body });

function media(over: Record<string, unknown> = {}) {
  return {
    id: 5,
    media_type: "manga",
    format: "manga",
    release_status: "releasing",
    title: "Frieren",
    original_title: "Frieren",
    description: null,
    start_date: null,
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

describe("media page > Refresh now", () => {
  it("force-refreshes the item and shows the new data", async () => {
    let fresh = false;
    const m = mockApi({
      ...auth,
      "GET /api/media/5": () => ok(media(fresh ? { latest_chapter: 1200, latest_chapter_source: "mangaupdates" } : {})),
      "POST /api/media/5/refresh": () => {
        fresh = true;
        return ok(media({ latest_chapter: 1200, latest_chapter_source: "mangaupdates" }));
      },
    });
    renderApp("/watch/media/5");
    await userEvent.click(await screen.findByRole("button", { name: "Refresh now" }));
    expect(await screen.findByText("Refreshed from the sources.")).toBeInTheDocument();
    expect(await screen.findByText(/ch\. 1200 \(MangaUpdates/)).toBeInTheDocument();
    expect(m.calls.some((c) => c.key === "POST /api/media/5/refresh")).toBe(true);
  });

  it("shows why a refresh failed and stays usable", async () => {
    mockApi({
      ...auth,
      "GET /api/media/5": ok(media()),
      "POST /api/media/5/refresh": {
        status: 502,
        body: { error: { code: "bad_gateway", message: "Refresh failed: down" } },
      },
    });
    renderApp("/watch/media/5");
    const button = await screen.findByRole("button", { name: "Refresh now" });
    await userEvent.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent("Refresh failed: down");
    await waitFor(() => expect(button).toBeEnabled());
  });
});
