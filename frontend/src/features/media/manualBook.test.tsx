import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, mockViewport, renderApp, status, user, type Mocked } from "@/test/utils";
import { EMPTY_MANUAL_BOOK, cleanIsbn, isbnProblem, validateManualBook } from "./manualBook";

const auth = {
  "GET /api/auth/status": status({ authenticated: true, user }),
  "GET /api/me/preferences": { status: 200, body: { title_language: "english", ui_mode: "auto" } } as Mocked,
  "GET /api/groups": { status: 200, body: { items: [] } } as Mocked,
};
const ok = (body: unknown): Mocked => ({ status: 200, body });
const created = (id: number, warnings: string[] = []): Mocked => ({
  status: 201,
  body: { id, media_type: "book", title: "Dune", warnings },
});
const duplicate = (mediaId: number): Mocked => ({
  status: 409,
  body: {
    error: {
      code: "conflict",
      message: "A book with this ISBN already exists",
      request_id: null,
      details: { media_id: mediaId, isbn: "9780441172719" },
    },
  },
});

const noResults = { query: "Dune", results: [], message: null, providers: [] };

/** A hand-made book as `GET /api/media/:id` answers it (no provider ids, source manual). */
function manualBook(over: Record<string, unknown> = {}) {
  return {
    id: 42,
    media_type: "book",
    format: "novel",
    release_status: "finished",
    title: "Dune",
    original_title: "Dune",
    description: null,
    start_date: "1965-01-01",
    end_date: null,
    season: null,
    season_year: null,
    unit_count: 412,
    latest_chapter: null,
    latest_chapter_source: null,
    latest_chapter_at: null,
    volume_count: null,
    unit_duration_minutes: null,
    subtitle: null,
    publisher: null,
    language: null,
    edition: null,
    source: "manual",
    country_of_origin: null,
    is_adult: false,
    average_score: null,
    metadata_refreshed_at: null,
    units_refreshed_at: null,
    titles: [],
    genres: [],
    tags: [],
    credits: [{ name: "Frank Herbert", kind: "person", role: "author", is_main: true }],
    images: [],
    external_ids: [],
    units: [],
    relations: [],
    library_entry_id: null,
    ...over,
  };
}

describe("ISBN and form rules", () => {
  it("cleans an ISBN the way the server does", () => {
    expect(cleanIsbn(" ISBN 978-0-441-17271-9 ")).toBe("9780441172719");
    expect(cleanIsbn("0-8044-2957-x")).toBe("080442957X");
  });

  it("accepts valid ISBNs and names the problem with a bad one", () => {
    expect(isbnProblem("978-0-441-17271-9", 13)).toBeNull();
    expect(isbnProblem("0-8044-2957-X", 10)).toBeNull();
    expect(isbnProblem("", 13)).toBeNull();
    expect(isbnProblem("9780441172710", 13)).toBe("ISBN-13 is not valid (the check digit is wrong).");
    expect(isbnProblem("978044117271", 13)).toBe("ISBN-13 must have 13 digits.");
    expect(isbnProblem("0441172718", 10)).toBe("ISBN-10 is not valid (the check digit is wrong).");
    expect(isbnProblem("04411X2717", 10)).toBe("ISBN-10 must have 10 digits (the last may be X).");
  });

  it("builds the request body from the form and mirrors the server's messages", () => {
    const ok = validateManualBook({
      ...EMPTY_MANUAL_BOOK,
      title: "  Dune ",
      authors: "Frank Herbert\nfrank herbert\n  ",
      language: "EN",
      year: "1965",
      pageCount: "412",
      isbn13: "978-0-441-17271-9",
      isbn10: "0-441-17271-7",
      coverUrl: "https://covers.example.org/dune.jpg",
    });
    expect(ok.errors).toBeNull();
    expect(ok.body).toEqual({
      media_type: "book",
      title: "Dune",
      subtitle: null,
      authors: ["Frank Herbert"],
      publisher: null,
      year: 1965,
      language: "en",
      edition: null,
      page_count: 412,
      description: null,
      cover_url: "https://covers.example.org/dune.jpg",
      isbn10: "0441172717",
      isbn13: "9780441172719",
    });

    const bad = validateManualBook({
      ...EMPTY_MANUAL_BOOK,
      title: "",
      pageCount: "0",
      coverUrl: "ftp://example.org/a.jpg",
      isbn10: "0441172717",
      isbn13: "9780804429573",
    });
    expect(bad.body).toBeNull();
    expect(bad.errors).toEqual({
      title: "A book needs a title.",
      pageCount: "Page count must be a whole number of 1 or more.",
      coverUrl: "The cover must be an http or https image URL.",
      isbn13: "The ISBN-10 and ISBN-13 are not the same edition.",
    });
  });
});

describe("Can't find it? on book searches", () => {
  it("offers the action on a Read book search and prefills the title", async () => {
    const api = mockApi({ ...auth, "GET /api/search": ok(noResults) });
    renderApp("/read/search?q=Dune");
    const action = await screen.findByRole("button", { name: "Add a book manually" });
    await userEvent.click(action);
    expect(await screen.findByRole("form", { name: "Add a book manually" })).toBeInTheDocument();
    expect(screen.getByLabelText(/Title/)).toHaveValue("Dune");
    expect(api.calls.some((c) => c.key === "POST /api/media/manual")).toBe(false);
  });

  it("is not offered in the Watch module", async () => {
    mockApi({ ...auth, "GET /api/search": ok({ ...noResults, query: "Dune" }) });
    renderApp("/watch/search?q=Dune");
    await screen.findByLabelText("Search for a title");
    await waitFor(() => expect(screen.queryByText("Can't find it?")).not.toBeInTheDocument());
  });

  it("shows the form full-screen on a phone", async () => {
    mockViewport({ narrow: true, touch: true });
    mockApi({ ...auth, "GET /api/search": ok(noResults) });
    renderApp("/read/search?q=Dune");
    await userEvent.click(await screen.findByRole("button", { name: "Add a book manually" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a book manually" });
    expect(within(dialog).getByLabelText(/Title/)).toHaveValue("Dune");
  });
});

describe("adding a book by hand", () => {
  async function openForm(extra: Record<string, Mocked | ((req: Request) => Mocked)>) {
    const api = mockApi({ ...auth, "GET /api/search": ok(noResults), ...extra });
    renderApp("/read/search?q=Dune");
    await userEvent.click(await screen.findByRole("button", { name: "Add a book manually" }));
    await screen.findByRole("form", { name: "Add a book manually" });
    return api;
  }

  it("asks for a title before anything is sent", async () => {
    const api = await openForm({});
    await userEvent.clear(screen.getByLabelText(/Title/));
    await userEvent.click(screen.getByRole("button", { name: "Add book" }));
    expect(await screen.findByText("A book needs a title.")).toBeInTheDocument();
    expect(screen.getByLabelText(/Title/)).toHaveAttribute("aria-invalid", "true");
    expect(api.calls.some((c) => c.key === "POST /api/media/manual")).toBe(false);
  });

  it("shows a page count message and sends nothing for an invalid page count", async () => {
    const api = await openForm({});
    await userEvent.type(screen.getByLabelText("Page count"), "0");
    await userEvent.click(screen.getByRole("button", { name: "Add book" }));
    expect(await screen.findByText("Page count must be a whole number of 1 or more.")).toBeInTheDocument();
    expect(api.calls.some((c) => c.key === "POST /api/media/manual")).toBe(false);
  });

  it("submits, then opens the new book with a confirmation", async () => {
    const api = await openForm({
      "POST /api/media/manual": created(42),
      "GET /api/media/42": ok(manualBook()),
    });
    await userEvent.type(screen.getByLabelText("Authors"), "Frank Herbert");
    await userEvent.type(screen.getByLabelText("Page count"), "412");
    await userEvent.click(screen.getByRole("button", { name: "Add book" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Dune" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Book added. Add it to your library to track its pages.");
    const post = api.calls.find((c) => c.key === "POST /api/media/manual");
    expect(post?.body).toMatchObject({ title: "Dune", authors: ["Frank Herbert"], page_count: 412 });
  });

  it("offers the existing book when the ISBN is already known", async () => {
    await openForm({ "POST /api/media/manual": duplicate(7) });
    await userEvent.type(screen.getByLabelText("ISBN-13"), "978-0-441-17271-9");
    await userEvent.click(screen.getByRole("button", { name: "Add book" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("A book with this ISBN is already in LumTracker");
    expect(within(alert).getByRole("link", { name: "Open the existing book" })).toHaveAttribute(
      "href",
      "/read/media/7",
    );
  });

  it("passes the cover warnings on to the new book's page", async () => {
    await openForm({
      "POST /api/media/manual": created(42, ["The cover could not be saved (404); the book was created without it"]),
      "GET /api/media/42": ok(manualBook()),
    });
    await userEvent.click(screen.getByRole("button", { name: "Add book" }));
    expect(await screen.findByText(/the book was created without it/)).toBeInTheDocument();
  });
});

describe("a book added by hand", () => {
  it("is labelled, has no refresh button and is not refreshed from providers", async () => {
    mockApi({ ...auth, "GET /api/media/42": ok(manualBook()) });
    renderApp("/read/media/42");
    expect(await screen.findByText("Added by hand")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /refresh/i })).not.toBeInTheDocument();
  });
});
