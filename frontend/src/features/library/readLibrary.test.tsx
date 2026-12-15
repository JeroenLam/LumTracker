import { screen, within } from "@testing-library/react";
import { mockApi, mockViewport, renderApp, status, user, type Mocked } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

/** A library entry as `GET /api/library` answers it: the media summary carries the book fields. */
function entry(id: number, media: Record<string, unknown>, over: Record<string, unknown> = {}) {
  return {
    id,
    status: "current",
    progress: 0,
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
      id: 100 + id,
      title: `Title ${id}`,
      original_title: `Title ${id}`,
      media_type: "manga",
      format: null,
      release_status: "finished",
      unit_count: null,
      units_out: null,
      latest_chapter: null,
      latest_chapter_source: null,
      latest_chapter_at: null,
      airing: false,
      volume_count: null,
      cover_url: null,
      genres: [],
      year: null,
      ...media,
    },
    ...over,
  };
}

const dune = entry(
  1,
  {
    title: "Dune",
    original_title: "Dune",
    media_type: "book",
    format: "novel",
    unit_count: 480,
    units_out: 480,
    year: 1965,
    publisher: "Chilton Books",
    authors: ["Frank Herbert"],
  },
  { progress: 212 },
);

const onePiece = entry(
  2,
  { title: "One Piece", unit_count: 12, units_out: 12, year: 1997, authors: [], publisher: null },
  { progress: 3 },
);

const stats: Mocked = {
  status: 200,
  body: {
    total: 2,
    by_status: { planning: 0, current: 2, completed: 0, paused: 0, dropped: 0, repeating: 0 },
    by_type: { manga: 1, book: 1 },
    mean_score: null,
    minutes_watched: 0,
    units_consumed: {},
  },
};

const list = (items: unknown[]): Mocked => ({
  status: 200,
  body: { items, total: items.length, limit: 24, offset: 0 },
});

describe("Read library", () => {
  it("shows page progress for a book and chapter progress for manga", async () => {
    mockApi({
      ...auth,
      "GET /api/library": list([dune, onePiece]),
      "GET /api/library/stats": stats,
    });
    renderApp("/read/library");

    expect(await screen.findByText("Page 212 of 480")).toBeInTheDocument();
    expect(screen.getByText("3 / 12 chapters")).toBeInTheDocument();

    const bar = screen.getByRole("progressbar", { name: "Progress for Dune" });
    expect(bar).toHaveAttribute("aria-valuenow", "212");
    expect(bar).toHaveAttribute("aria-valuemax", "480");
    const manga = screen.getByRole("progressbar", { name: "Progress for One Piece" });
    expect(manga).toHaveAttribute("aria-valuemax", "12");
  });

  it("shows the authors and the publisher with the year for a book, not for manga", async () => {
    mockApi({
      ...auth,
      "GET /api/library": list([dune, onePiece]),
      "GET /api/library/stats": stats,
    });
    renderApp("/read/library");

    expect(await screen.findByTestId("entry-authors")).toHaveTextContent("by Frank Herbert");
    expect(screen.getAllByTestId("entry-authors")).toHaveLength(1);
    const meta = screen.getAllByTestId("entry-meta").map((n) => n.textContent);
    expect(meta).toContain("1965 · Chilton Books");
  });

  it("offers only the Read module's types as chips", async () => {
    mockApi({
      ...auth,
      "GET /api/library": list([dune, onePiece]),
      "GET /api/library/stats": stats,
    });
    renderApp("/read/library");
    const group = await screen.findByRole("group", { name: "Media type" });
    const chips = within(group)
      .getAllByRole("button")
      .map((b) => b.textContent?.replace(/\d+/g, "").trim());
    expect(chips).toEqual(["All", "Manga", "Books"]);
  });

  it("never shows a behind count for a book", async () => {
    mockApi({
      ...auth,
      "GET /api/library": list([dune, { ...onePiece, behind: 9 }]),
      "GET /api/library/stats": stats,
    });
    renderApp("/read/library");
    await screen.findByText("Page 212 of 480");
    // Manga keeps its count; the book (480 pages unread) shows none.
    const badges = screen.getAllByTestId("behind-badge").map((b) => b.textContent);
    expect(badges).toEqual(["9 behind"]);
  });

  it("keeps the book's page line in the mobile layout", async () => {
    mockViewport({ narrow: true, touch: true });
    mockApi({
      ...auth,
      "GET /api/library": list([dune]),
      "GET /api/library/stats": stats,
    });
    renderApp("/read/library");
    expect(await screen.findByText("Page 212 of 480")).toBeVisible();
    expect(screen.getByTestId("entry-authors")).toHaveTextContent("Frank Herbert");
  });
});
