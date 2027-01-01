import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, mockViewport, renderApp, status, user, type Mocked } from "@/test/utils";
import { bookEditBody, bookFieldsOf, formFieldOfLoc } from "./bookEdit";
import { authorList } from "./manualBook";
import type { MediaDetail } from "./api";

const auth = {
  "GET /api/auth/status": status({ authenticated: true, user }),
  "GET /api/me/preferences": { status: 200, body: { title_language: "english", ui_mode: "auto" } } as Mocked,
};
const ok = (body: unknown): Mocked => ({ status: 200, body });
const PATH = "/api/media/7/book";

/** A provider-sourced book with neutral sample data (`source` is null for provider books). */
function book(over: Record<string, unknown> = {}) {
  return {
    id: 7,
    media_type: "book",
    format: "novel",
    release_status: "finished",
    title: "The Example Book",
    original_title: "The Example Book",
    subtitle: "A Subtitle",
    description: "A short description.",
    start_date: "1999-05-01",
    end_date: null,
    season: null,
    season_year: null,
    unit_count: 300,
    latest_chapter: null,
    latest_chapter_source: null,
    latest_chapter_at: null,
    volume_count: null,
    unit_duration_minutes: null,
    subtitle_text: null,
    publisher: "Example Press",
    language: "en",
    edition: "1st ed.",
    country_of_origin: null,
    is_adult: false,
    average_score: null,
    metadata_refreshed_at: null,
    units_refreshed_at: null,
    source: null,
    pinned_fields: [],
    titles: [],
    genres: [],
    tags: [],
    credits: [
      { name: "Jane Author", kind: "person", role: "author", is_main: true },
      { name: "Alex Writer", kind: "person", role: "author", is_main: false },
    ],
    images: [],
    external_ids: [
      { provider: "isbn13", external_id: "9780306406157", url: null },
      { provider: "isbn10", external_id: "0306406152", url: null },
      { provider: "openlibrary", external_id: "OL1W", url: "https://openlibrary.org/works/OL1W" },
    ],
    units: [],
    relations: [],
    library_entry_id: 9,
    ...over,
  };
}

function entry() {
  return {
    id: 9,
    status: "current",
    progress: 10,
    score: null,
    repeat_count: 0,
    started_on: null,
    completed_on: null,
    notes: null,
    created_at: "2026-02-01T00:00:00Z",
    updated_at: "2026-02-01T00:00:00Z",
    media: {},
    seasons: [],
    completed_unit_ids: [],
    season_scores: [],
  };
}

function setup(media: Record<string, unknown> = book(), patch: Mocked | ((req: Request) => Mocked) = ok(book())) {
  return mockApi({
    ...auth,
    "GET /api/media/7": ok(media),
    "GET /api/library/9": ok(entry()),
    "GET /api/groups": ok({ items: [] }),
    [`PATCH ${PATH}`]: patch,
  });
}

/** The PATCH bodies sent to the book's edit endpoint, in order. */
const sent = (api: { calls: { key: string; body: unknown }[] }) =>
  api.calls.filter((c) => c.key === `PATCH ${PATH}`).map((c) => c.body as Record<string, unknown>);

async function openEdit() {
  await userEvent.click(await screen.findByRole("button", { name: "Edit details" }));
  return screen.getByRole("form", { name: "Edit book details" });
}

describe("book edit: helpers", () => {
  it("prefills the form from the book, with authors one per line", () => {
    const fields = bookFieldsOf(book() as unknown as MediaDetail);
    expect(fields).toMatchObject({
      title: "The Example Book",
      subtitle: "A Subtitle",
      authors: "Jane Author\nAlex Writer",
      year: "1999",
      pageCount: "300",
      language: "en",
      isbn10: "0306406152",
      isbn13: "9780306406157",
      coverUrl: "",
    });
  });

  it("sends nothing for an unchanged form, so nothing is pinned", () => {
    const media = book() as unknown as MediaDetail;
    // The author order is not a change; the form holds the same names in another order.
    const reordered = { ...bookFieldsOf(media), authors: "Alex Writer\nJane Author" };
    expect(bookEditBody(media, bookFieldsOf(media))).toEqual({});
    expect(bookEditBody(media, reordered)).toEqual({});
  });

  it("sends the ISBN pair when either ISBN changes, and clears both on a blank", () => {
    const media = book() as unknown as MediaDetail;
    const f = bookFieldsOf(media);
    expect(bookEditBody(media, { ...f, isbn10: "" })).toEqual({ isbn10: null, isbn13: "9780306406157" });
    expect(bookEditBody(media, { ...f, isbn13: "" })).toEqual({ isbn10: "0306406152", isbn13: null });
  });

  it("maps a 422 location to the form field it names", () => {
    expect(formFieldOfLoc(["body", "page_count"])).toBe("pageCount");
    expect(formFieldOfLoc(["body", "cover_url"])).toBe("coverUrl");
    expect(formFieldOfLoc(["body", "unknown"])).toBeNull();
    expect(formFieldOfLoc(undefined)).toBeNull();
  });

  it("drops blank and repeated author names", () => {
    expect(authorList(" Jane  Author \n\njane author\nAlex Writer")).toEqual(["Jane Author", "Alex Writer"]);
  });
});

describe("book edit form", () => {
  it("is opened from the book page and prefilled from the book", async () => {
    setup();
    renderApp("/read/media/7");
    const form = await openEdit();
    expect(within(form).getByLabelText(/^Title/)).toHaveValue("The Example Book");
    expect(within(form).getByLabelText("Author 1")).toHaveValue("Jane Author");
    expect(within(form).getByLabelText("Author 2")).toHaveValue("Alex Writer");
    expect(within(form).getByLabelText("Publisher")).toHaveValue("Example Press");
    expect(within(form).getByLabelText("Year")).toHaveValue("1999");
    expect(within(form).getByLabelText("Page count")).toHaveValue("300");
    expect(within(form).getByLabelText("ISBN-10")).toHaveValue("0306406152");
  });

  it("sends only the changed fields", async () => {
    const api = setup();
    renderApp("/read/media/7");
    const form = await openEdit();
    await userEvent.clear(within(form).getByLabelText("Publisher"));
    await userEvent.type(within(form).getByLabelText("Publisher"), "New Press");
    await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(sent(api)).toEqual([{ publisher: "New Press" }]));
  });

  it("sends null for a cleared clearable field", async () => {
    const api = setup();
    renderApp("/read/media/7");
    const form = await openEdit();
    await userEvent.clear(within(form).getByLabelText("Subtitle"));
    await userEvent.clear(within(form).getByLabelText("Year"));
    await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(sent(api)).toEqual([{ subtitle: null, year: null }]));
  });

  it("removes an author row and sends the whole list, and adds one", async () => {
    const api = setup();
    renderApp("/read/media/7");
    const form = await openEdit();
    await userEvent.click(within(form).getByRole("button", { name: "Remove author 1" }));
    await userEvent.click(within(form).getByRole("button", { name: "Add author" }));
    await userEvent.type(within(form).getByLabelText("Author 2"), "Casey Third");
    await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(sent(api)).toEqual([{ authors: ["Alex Writer", "Casey Third"] }]));
  });

  it("closes after saving, with the saved book on the page", async () => {
    const api = setup(book(), ok(book({ title: "Renamed Book" })));
    renderApp("/read/media/7");
    const form = await openEdit();
    await userEvent.clear(within(form).getByLabelText(/^Title/));
    await userEvent.type(within(form).getByLabelText(/^Title/), "Renamed Book");
    await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Edit book details" })).not.toBeInTheDocument());
    expect(sent(api)).toEqual([{ title: "Renamed Book" }]);
    expect(screen.getByRole("heading", { name: "Renamed Book" })).toBeInTheDocument();
  });

  it("shows the 409 ISBN message with a link to the existing book and keeps the form open", async () => {
    setup(
      book(),
      {
        status: 409,
        body: {
          error: { code: "conflict", message: "A book with this ISBN already exists", details: { media_id: 12 } },
        },
      },
    );
    renderApp("/read/media/7");
    const form = await openEdit();
    await userEvent.clear(within(form).getByLabelText("ISBN-10"));
    await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    const link = await screen.findByRole("link", { name: "Open the existing book" });
    expect(link).toHaveAttribute("href", "/read/media/12");
    expect(screen.getByText(/already in LumTracker/)).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Edit book details" })).toBeInTheDocument();
  });

  it("shows a 422 cover message next to the cover field and keeps the form open", async () => {
    setup(
      book(),
      { status: 422, body: { detail: "The image could not be cached; the book is unchanged" } },
    );
    renderApp("/read/media/7");
    const form = await openEdit();
    await userEvent.type(within(form).getByLabelText("Cover image URL"), "https://img.example.com/c.jpg");
    await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    const cover = within(form).getByLabelText("Cover image URL");
    await waitFor(() => expect(cover).toHaveAttribute("aria-invalid", "true"));
    const error = document.getElementById("eb-coverUrl-error");
    expect(error).toHaveTextContent("The image could not be cached; the book is unchanged");
    expect(form).toBeInTheDocument();
  });

  it("maps a validation error of a field to that field", async () => {
    setup(
      book(),
      { status: 422, body: { detail: [{ loc: ["body", "page_count"], msg: "Input should be greater than 0" }] } },
    );
    renderApp("/read/media/7");
    const form = await openEdit();
    await userEvent.clear(within(form).getByLabelText("Page count"));
    await userEvent.type(within(form).getByLabelText("Page count"), "5");
    await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    expect(await within(form).findByText("Input should be greater than 0")).toBeInTheDocument();
  });

  it("sends no cover for a blank cover field, and null when the current cover is removed", async () => {
    const withCover = book({ images: [{ kind: "cover", url: "/covers/7.jpg", width: null, height: null }] });
    const api = setup(withCover);
    renderApp("/read/media/7");
    const form = await openEdit();
    await userEvent.click(within(form).getByRole("checkbox", { name: "Remove the current cover" }));
    await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(sent(api)).toEqual([{ cover_url: null }]));
  });

  it("refuses an invalid ISBN before anything is sent", async () => {
    const api = setup();
    renderApp("/read/media/7");
    const form = await openEdit();
    await userEvent.clear(within(form).getByLabelText("ISBN-13"));
    await userEvent.type(within(form).getByLabelText("ISBN-13"), "9780306406158");
    await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    expect(await within(form).findByText(/check digit is wrong/)).toBeInTheDocument();
    expect(sent(api)).toEqual([]);
  });

  it("uses the full-screen sheet on a phone, with Save and Cancel in the sheet footer", async () => {
    mockViewport({ narrow: true, touch: true, screen: 390 });
    setup();
    renderApp("/read/media/7");
    await userEvent.click(await screen.findByRole("button", { name: "Edit details" }));
    const dialog = screen.getByRole("dialog", { name: "Edit details" });
    expect(dialog.className).toContain("h-dvh");
    const form = screen.getByRole("form", { name: "Edit book details" });
    expect(within(form).getByRole("button", { name: "Save changes" }).parentElement?.className).toContain("sticky");
  });
});

describe("book edit: pinned fields", () => {
  it("shows the edited mark and a reset action for pinned fields of a provider book, and resets one", async () => {
    const api = setup(book({ pinned_fields: ["publisher"] }), (req) =>
      req.method === "PATCH" ? ok(book({ publisher: "Provider Press", pinned_fields: [] })) : ok({}),
    );
    renderApp("/read/media/7");
    const form = await openEdit();
    expect(within(form).getByText("edited")).toBeInTheDocument();
    await userEvent.click(within(form).getByRole("button", { name: "Reset to provider data for Publisher" }));
    await waitFor(() => expect(within(form).getByLabelText("Publisher")).toHaveValue("Provider Press"));
    expect(within(form).queryByText("edited")).not.toBeInTheDocument();
    expect(sent(api)).toEqual([{ reset: ["publisher"] }]);
  });

  it("shows the reset failure (a 502) next to the field", async () => {
    setup(
      book({ pinned_fields: ["publisher"] }),
      {
        status: 502,
        body: { detail: "The fields were handed back to the providers, but the refresh failed. Retry with POST /api/media/7/refresh." },
      },
    );
    renderApp("/read/media/7");
    const form = await openEdit();
    await userEvent.click(within(form).getByRole("button", { name: "Reset to provider data for Publisher" }));
    expect(await within(form).findByText(/Retry with POST \/api\/media\/7\/refresh/)).toBeInTheDocument();
  });

  it("shows no edited mark and no reset action on a book added by hand, with a hint why", async () => {
    setup(book({ source: "manual", pinned_fields: ["publisher"] }));
    renderApp("/read/media/7");
    const form = await openEdit();
    expect(within(form).queryByText("edited")).not.toBeInTheDocument();
    expect(within(form).queryByRole("button", { name: /Reset to provider data/ })).not.toBeInTheDocument();
    expect(within(form).getByTestId("manual-hint")).toHaveTextContent("added by hand");
  });

  it("shows no edited mark for a provider book without pinned fields", async () => {
    setup(book({ pinned_fields: [] }));
    renderApp("/read/media/7");
    const form = await openEdit();
    expect(within(form).queryByText("edited")).not.toBeInTheDocument();
    expect(within(form).queryByRole("button", { name: /Reset to provider data/ })).not.toBeInTheDocument();
  });

  it("names the pin of a cover and an ISBN by their pinnable names", async () => {
    setup(book({ pinned_fields: ["cover", "isbn10"] }));
    renderApp("/read/media/7");
    const form = await openEdit();
    expect(within(form).getAllByText("edited")).toHaveLength(2);
  });
});
