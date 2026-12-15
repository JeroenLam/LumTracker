import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, mockViewport, renderApp, status, user, type Mocked } from "@/test/utils";

const auth = {
  "GET /api/auth/status": status({ authenticated: true, user }),
  "GET /api/me/preferences": { status: 200, body: { title_language: "english", ui_mode: "auto" } } as Mocked,
};
const ok = (body: unknown): Mocked => ({ status: 200, body });

const media = {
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
  latest_chapter: null,
  latest_chapter_source: null,
  latest_chapter_at: null,
  volume_count: null,
  unit_duration_minutes: 24,
  country_of_origin: "JP",
  is_adult: false,
  average_score: 90,
  metadata_refreshed_at: null,
  units_refreshed_at: null,
  titles: [{ kind: "english", title: "Frieren: Beyond Journey's End", language: "en" }],
  genres: ["Adventure"],
  tags: [],
  credits: [{ name: "Madhouse", kind: "company", role: "studio", is_main: true }],
  images: [{ kind: "cover", url: "https://img/c.jpg", width: null, height: null }],
  external_ids: [{ provider: "anilist", external_id: "154587", url: "https://anilist.co/anime/154587" }],
  units: [],
  relations: [],
  library_entry_id: null,
};

const api = {
  ...auth,
  "GET /api/media/5": ok(media),
  "GET /api/groups": ok({ items: [] }),
  "GET /api/media/5/franchise": ok({ parts: [] }),
};

describe("media page in the mobile layout", () => {
  beforeEach(() => {
    mockViewport({ narrow: true });
  });

  it("collapses sections into accordions in the usual order, poster and title first", async () => {
    mockApi(api);
    renderApp("/watch/media/5");
    const h1 = await screen.findByRole("heading", { level: 1, name: "Frieren" });
    expect(screen.getByRole("img", { name: "Cover of Frieren" })).toBeInTheDocument();
    const buttons = screen
      .getAllByRole("heading", { level: 2 })
      .map((h) => within(h).getByRole("button"));
    expect(buttons.map((b) => b.textContent)).toEqual([
      "Genres and tags",
      "Your library",
      "Episodes",
      "Description",
      "Also known as",
      "Credits",
      "Sources",
    ]);
    // Poster and title come before every section.
    expect(h1.compareDocumentPosition(buttons[0]!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // Tags and the library panel start open; the rest are collapsed.
    const open = buttons.filter((b) => b.getAttribute("aria-expanded") === "true").map((b) => b.textContent);
    expect(open).toEqual(["Genres and tags", "Your library"]);
    expect(screen.getByRole("button", { name: "Add to library" })).toBeVisible();
    expect(screen.getByText("An elf travels.")).not.toBeVisible();
  });

  it("opens and closes a section on tap", async () => {
    mockApi(api);
    renderApp("/watch/media/5");
    const toggle = await screen.findByRole("button", { name: "Description" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("An elf travels.")).toBeVisible();
    expect(toggle.getAttribute("aria-controls")).toBe(screen.getByText("An elf travels.").closest("div")!.id);
    await userEvent.click(toggle);
    expect(screen.getByText("An elf travels.")).not.toBeVisible();
  });

  it("the desktop layout has plain headings, not accordions", async () => {
    mockViewport({ narrow: false });
    mockApi(api);
    renderApp("/watch/media/5");
    expect(await screen.findByRole("heading", { level: 2, name: "Description" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Description" })).toBeNull();
    expect(screen.getByText("An elf travels.")).toBeVisible();
  });
});
