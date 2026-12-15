import { screen, waitFor, within } from "@testing-library/react";
import { vi } from "vitest";
import userEvent from "@testing-library/user-event";
import { mockApi, mockViewport, renderApp, status, user, type Mocked } from "@/test/utils";
import { clampPage } from "./bookPages";

const auth = {
  "GET /api/auth/status": status({ authenticated: true, user }),
  "GET /api/me/preferences": { status: 200, body: { title_language: "english", ui_mode: "auto" } } as Mocked,
};
const ok = (body: unknown): Mocked => ({ status: 200, body });

/** A book as `GET /api/media/:id` answers it (Dune, 340 pages, in the library at page 120). */
function book(over: Record<string, unknown> = {}) {
  return {
    id: 7,
    media_type: "book",
    format: "novel",
    release_status: "finished",
    title: "Dune",
    original_title: "Dune: Book One",
    subtitle: "Book One of the Dune Chronicles",
    description: "Arrakis, the desert planet.",
    start_date: "1965-08-01",
    end_date: null,
    season: null,
    season_year: null,
    unit_count: 340,
    latest_chapter: null,
    latest_chapter_source: null,
    latest_chapter_at: null,
    volume_count: null,
    unit_duration_minutes: null,
    subtitle_text: null,
    publisher: "Chilton Books",
    language: "en",
    edition: "1st ed., hardcover",
    country_of_origin: null,
    is_adult: false,
    average_score: 85,
    metadata_refreshed_at: null,
    units_refreshed_at: null,
    titles: [
      { kind: "english", title: "Dune", language: "en" },
      { kind: "native", title: "デューン", language: "ja" },
    ],
    genres: ["Science fiction"],
    tags: [],
    credits: [
      { name: "Frank Herbert", kind: "person", role: "author", is_main: true },
      { name: "A Translator", kind: "person", role: "translator", is_main: false },
    ],
    images: [{ kind: "cover", url: "https://img/dune.jpg", width: null, height: null }],
    external_ids: [
      { provider: "isbn13", external_id: "9780441172719", url: null },
      { provider: "isbn10", external_id: "0441172717", url: null },
      { provider: "openlibrary", external_id: "OL893415W", url: "https://openlibrary.org/works/OL893415W" },
      { provider: "googlebooks", external_id: "B1hSG45JCX4C", url: null },
    ],
    units: [],
    relations: [],
    library_entry_id: 9,
    ...over,
  };
}

/** The library entry as `GET /api/library/:id` answers it. */
function entry(over: Record<string, unknown> = {}) {
  return {
    id: 9,
    status: "current",
    progress: 120,
    score: 90,
    repeat_count: 0,
    started_on: "2026-02-01",
    completed_on: null,
    notes: null,
    created_at: "2026-02-01T00:00:00Z",
    updated_at: "2026-02-01T00:00:00Z",
    media: {},
    seasons: [],
    completed_unit_ids: [],
    season_scores: [],
    ...over,
  };
}

function setup(media = book(), e = entry()) {
  return mockApi({
    ...auth,
    "GET /api/media/7": ok(media),
    "GET /api/library/9": ok(e),
    "GET /api/groups": ok({ items: [] }),
    "PATCH /api/library/9": ok(e),
  });
}

/** The PATCH bodies sent to the library entry, in order. */
const patches = (api: { calls: { key: string; body: unknown }[] }) =>
  api.calls.filter((c) => c.key === "PATCH /api/library/9").map((c) => c.body as Record<string, unknown>);

describe("clampPage", () => {
  it("keeps a page between 0 and the page count, and never clamps an unknown count", () => {
    expect(clampPage(999, 340)).toBe(340);
    expect(clampPage(-5, 340)).toBe(0);
    expect(clampPage(12.9, 340)).toBe(12);
    expect(clampPage(NaN, 340)).toBe(0);
    expect(clampPage(999, null)).toBe(999);
    expect(clampPage(-1, null)).toBe(0);
  });
});

describe("book page", () => {
  it("sets the current page through the number input, clamped to the page count", async () => {
    const api = setup();
    renderApp("/read/media/7");
    const input = await screen.findByRole("spinbutton", { name: "Current page" });
    expect(input).toHaveValue(120);
    expect(input).toHaveAttribute("max", "340");
    expect(screen.getByTestId("page-position")).toHaveTextContent("Page 120 of 340");

    await userEvent.clear(input);
    await userEvent.type(input, "999");
    await userEvent.click(screen.getByRole("button", { name: "Set page" }));
    await waitFor(() => expect(patches(api)).toEqual([{ progress: 340 }]));
  });

  it("allows any page of a book whose page count is unknown", async () => {
    const api = setup(book({ unit_count: null }));
    renderApp("/read/media/7");
    const input = await screen.findByRole("spinbutton", { name: "Current page" });
    expect(input).not.toHaveAttribute("max");
    await userEvent.clear(input);
    await userEvent.type(input, "999");
    await userEvent.click(screen.getByRole("button", { name: "Set page" }));
    await waitFor(() => expect(patches(api)).toEqual([{ progress: 999 }]));
  });

  it("steps by +1 and +10 and stops at the last page", async () => {
    const api = setup(book(), entry({ progress: 335 }));
    renderApp("/read/media/7");
    await screen.findByRole("spinbutton", { name: "Current page" });
    await userEvent.click(screen.getByRole("button", { name: "+10" }));
    await waitFor(() => expect(patches(api)).toEqual([{ progress: 340 }]));
  });

  it("disables the steps once the last page is reached", async () => {
    setup(book(), entry({ progress: 340 }));
    renderApp("/read/media/7");
    await screen.findByRole("spinbutton", { name: "Current page" });
    expect(screen.getByRole("button", { name: "+1" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "+10" })).toBeDisabled();
  });

  it("'Mark finished' sets the page to the page count and the status to completed", async () => {
    const api = setup();
    renderApp("/read/media/7");
    await userEvent.click(await screen.findByRole("button", { name: "Mark finished" }));
    await waitFor(() => expect(patches(api)).toEqual([{ progress: 340, status: "completed" }]));
  });

  it("labels the library dates for a book as started and finished", async () => {
    setup();
    renderApp("/read/media/7");
    const panel = await screen.findByRole("heading", { name: "Your library" });
    const section = panel.closest("section")!;
    expect(await within(section).findByLabelText("Finished")).toBeInTheDocument();
    expect(within(section).getByLabelText("Started")).toBeInTheDocument();
    expect(within(section).queryByLabelText(/^Progress/)).toBeNull();
  });

  it("lists the sections in order, with the book facts first", async () => {
    setup();
    renderApp("/read/media/7");
    await screen.findByRole("heading", { level: 1, name: "Dune" });
    expect(screen.getByText("Book One of the Dune Chronicles")).toBeInTheDocument();
    expect(screen.getByText("Frank Herbert")).toBeInTheDocument();
    expect(screen.getByText("Chilton Books")).toBeInTheDocument();
    expect(screen.getByText("English")).toBeInTheDocument();
    expect(screen.getByText("1st ed., hardcover")).toBeInTheDocument();
    expect(screen.getByText("340")).toBeInTheDocument();
    expect(screen.getByText("9780441172719")).toBeInTheDocument();

    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings).toEqual([
      "Description",
      "Genres",
      "Also known as",
      "Credits",
      "Sources",
      "Your library",
    ]);
  });

  it("copies ISBNs and names the sources with attribution", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    setup();
    renderApp("/read/media/7");
    await userEvent.click(await screen.findByRole("button", { name: "Copy ISBN-13 9780441172719" }));
    expect(writeText).toHaveBeenCalledWith("9780441172719");
    expect(await screen.findByRole("button", { name: "Copy ISBN-10 0441172717" })).toBeInTheDocument();

    const sources = screen.getByRole("heading", { name: "Sources" }).closest("section")!;
    expect(within(sources).getByRole("link", { name: "Open Library" })).toHaveAttribute(
      "href",
      "https://openlibrary.org/works/OL893415W",
    );
    expect(within(sources).getByRole("link", { name: "Google Books" })).toHaveAttribute(
      "href",
      "https://books.google.com",
    );
    expect(screen.getByTestId("attribution")).toHaveTextContent("Book data from Open Library and Google Books");
  });

  it("'Wrong match?' and the refresh button are there as for other media", async () => {
    setup();
    renderApp("/read/media/7");
    expect(await screen.findByRole("button", { name: "Wrong match?" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh now" })).toBeInTheDocument();
  });

  it("opens under the old /media/:id URL and redirects to the Read module", async () => {
    setup();
    const { router } = renderApp("/media/7");
    await screen.findByRole("heading", { level: 1, name: "Dune" });
    await waitFor(() => expect(router.state.location.pathname).toBe("/read/media/7"));
  });

  it("uses the accordion layout on a phone, cover first", async () => {
    mockViewport({ narrow: true, touch: true });
    setup();
    renderApp("/read/media/7");
    const h1 = await screen.findByRole("heading", { level: 1, name: "Dune" });
    const cover = screen.getByRole("img", { name: "Cover of Dune" });
    expect(cover.compareDocumentPosition(h1) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const buttons = screen
      .getAllByRole("heading", { level: 2 })
      .map((h) => within(h).getByRole("button"));
    expect(buttons.map((b) => b.textContent)).toEqual([
      "Description",
      "Genres",
      "Also known as",
      "Credits",
      "Sources",
      "Your library",
    ]);
    const open = buttons.filter((b) => b.getAttribute("aria-expanded") === "true").map((b) => b.textContent);
    expect(open).toEqual(["Genres", "Your library"]);
    expect(await screen.findByRole("button", { name: "Set page" })).toBeVisible();
  });
});
