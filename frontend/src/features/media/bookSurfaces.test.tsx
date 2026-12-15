import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";
import type { ContinueItem } from "@/features/home/api";
import type { SearchResponse } from "@/features/search/api";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const ok = (body: unknown): Mocked => ({ status: 200, body });

/** A book the user is reading on page 120 of 340, as the Continue section gets it. */
const dune: ContinueItem = {
  entry: {
    id: 3,
    status: "current",
    progress: 120,
    progress_volumes: null,
    score: null,
    notes: null,
    repeat_count: 0,
    started_on: null,
    completed_on: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    seasons: [],
    behind: null,
    media: {
      id: 13,
      title: "Dune",
      original_title: "Dune",
      media_type: "book",
      format: "novel",
      release_status: "finished",
      unit_count: 340,
      units_out: 340,
      volume_count: null,
      cover_url: null,
      genres: [],
      year: 1965,
      publisher: "Chilton Books",
      authors: ["Frank Herbert"],
      airing: false,
      latest_chapter: null,
      latest_chapter_source: null,
      latest_chapter_at: null,
    },
  },
  next_unit: null,
  next_progress: 121,
  behind: 0,
} as unknown as ContinueItem;

const homeBody = {
  entry_count: 1,
  continue: [dune],
  new_since: { groups: [], total_units: 0, latest: null },
  upcoming: [],
  planned: [],
};

describe("book on the Read home and search", () => {
  it("shows a book in Continue with its page X of Y and the next page", async () => {
    mockApi({ ...auth, "GET /api/home": ok(homeBody) });
    renderApp("/read/home");
    const card = await screen.findByTestId("continue-card");
    expect(within(card).getByTestId("page-progress")).toHaveTextContent("Page 120 of 340");
    expect(within(card).getByTestId("next-label")).toHaveTextContent("Page 121");
  });

  it("lists book results with their authors and year", async () => {
    const response: SearchResponse = {
      query: "dune",
      message: null,
      providers: [{ provider: "openlibrary", display_name: "Open Library", status: "ok", count: 1, error: null }],
      results: [
        {
          media_type: "book",
          title: "Dune",
          original_title: "Dune",
          format: "novel",
          year: 1965,
          cover_url: null,
          description: null,
          sources: [{ provider: "openlibrary", external_id: "OL893415W", title: "Dune", url: null }],
          media_id: null,
          in_library: false,
          library_entry_id: null,
          authors: ["Frank Herbert"],
        },
      ],
    } as unknown as SearchResponse;
    mockApi({ ...auth, "GET /api/search": ok(response) });
    renderApp("/read/search");
    await userEvent.type(await screen.findByLabelText("Search for a title"), "dune");
    expect(await screen.findByTestId("result-authors")).toHaveTextContent("by Frank Herbert");
    expect(screen.getByText("Books · 1965 · novel")).toBeInTheDocument();
  });
});
