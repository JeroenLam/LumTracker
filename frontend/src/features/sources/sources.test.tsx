import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Source } from "./api";
import { mockApi, mockViewport, renderApp, status, user } from "@/test/utils";

const auth = {
  "GET /api/auth/status": status({ authenticated: true, user }),
  "GET /api/me/preferences": { status: 200, body: { title_language: "english" } },
};

function source(over: Partial<Source> = {}): Source {
  return {
    name: "jikan",
    display_name: "Jikan",
    media_types: ["anime", "manga"],
    has_units: true,
    has_schedule: true,
    has_recommendations: true,
    discovery: ["trending"],
    globally_enabled: true,
    disabled_reason: null,
    user_enabled: true,
    effective_enabled: true,
    ...over,
  };
}

const keyed = source({
  name: "tmdb",
  display_name: "TMDB",
  media_types: ["movie", "series"],
  discovery: [],
  globally_enabled: false,
  disabled_reason: "TMDB requires an api_key",
  effective_enabled: false,
});

const mangadex = source({
  name: "mangadex",
  display_name: "MangaDex",
  media_types: ["manga"],
  discovery: [],
});

/** The group (`section`) under a media-type heading, e.g. the Anime group. */
const group = (heading: string) =>
  screen.getByRole("heading", { name: heading, level: 3 }).closest("section") as HTMLElement;

/** The row of one source inside a group (a shared source has one row per group). */
const rowIn = (heading: string, name: string) =>
  within(group(heading)).getByRole("heading", { name, level: 4 }).closest("li") as HTMLElement;

describe("settings > sources", () => {
  it("lists every source with status, reason and a switch", async () => {
    mockApi({
      ...auth,
      "GET /api/sources": { status: 200, body: [source(), keyed] },
    });
    renderApp("/settings/sources");
    expect(
      await screen.findByRole("heading", { name: "Settings" }),
    ).toBeInTheDocument();
    const jikan = within(await waitFor(() => rowIn("Anime", "Jikan")));
    expect(jikan.getByText("anime, manga · discovery")).toBeInTheDocument();
    expect(jikan.getByRole("switch", { name: "Use Jikan" })).toBeChecked();
    const tmdb = within(rowIn("Movies", "TMDB"));
    expect(tmdb.getByText("TMDB requires an api_key")).toBeInTheDocument();
    expect(tmdb.getByRole("switch", { name: "Use TMDB" })).toBeDisabled();
    expect(tmdb.getByRole("button", { name: "Test TMDB" })).toBeDisabled();
  });

  it("has a Settings entry for everyone and no Integrations tab for non-admins", async () => {
    const plain = { ...user, is_admin: false };
    mockApi({
      "GET /api/auth/status": status({ authenticated: true, user: plain }),
      "GET /api/me/preferences": { status: 200, body: { title_language: "english" } },
      "GET /api/sources": { status: 200, body: [] },
    });
    renderApp("/settings/sources");
    await screen.findByRole("heading", { name: "Settings" });
    expect(
      screen.getAllByRole("link", { name: "Settings" }).length,
    ).toBeGreaterThan(0);
    expect(
      screen.queryByRole("link", { name: "Integrations" }),
    ).not.toBeInTheDocument();
  });

  it("toggles optimistically and persists", async () => {
    let enabled = true;
    const api = mockApi({
      ...auth,
      "GET /api/sources": () => ({
        status: 200,
        body: [source({ user_enabled: enabled, effective_enabled: enabled })],
      }),
      "PUT /api/sources/jikan": () => {
        enabled = false;
        return {
          status: 200,
          body: source({ user_enabled: false, effective_enabled: false }),
        };
      },
    });
    renderApp("/settings/sources");
    const toggle = (await screen.findAllByRole("switch", { name: "Use Jikan" }))[0] as HTMLElement;
    await userEvent.click(toggle);
    await waitFor(() =>
      expect(
        screen.getAllByRole("switch", { name: "Use Jikan" })[0],
      ).not.toBeChecked(),
    );
    expect(
      api.calls.find((c) => c.key === "PUT /api/sources/jikan")?.body,
    ).toEqual({ enabled: false });
    // A shared source shows its status in each group.
    expect(screen.getAllByText("Off for you")).toHaveLength(2);
  });

  it("rolls the switch back and shows the error when saving fails", async () => {
    mockApi({
      ...auth,
      "GET /api/sources": { status: 200, body: [source()] },
      "PUT /api/sources/jikan": {
        status: 500,
        body: { error: { code: "x", message: "database is locked" } },
      },
    });
    renderApp("/settings/sources");
    await userEvent.click(
      (await screen.findAllByRole("switch", { name: "Use Jikan" }))[0] as HTMLElement,
    );
    // The error is shown in each group the source appears in.
    expect((await screen.findAllByText("database is locked")).length).toBeGreaterThan(0);
    await waitFor(() =>
      expect(screen.getAllByRole("switch", { name: "Use Jikan" })[0]).toBeChecked(),
    );
  });

  it("shows latency after a successful test", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/sources": { status: 200, body: [source()] },
      "POST /api/sources/jikan/test": {
        status: 200,
        body: { ok: true, latency_ms: 123, error: null, media_type: "anime" },
      },
    });
    renderApp("/settings/sources");
    await userEvent.click(
      (await screen.findAllByRole("button", { name: "Test Jikan" }))[0] as HTMLElement,
    );
    expect(await screen.findByText(/answered in 123 ms/)).toBeInTheDocument();
    expect(
      api.calls.some((c) => c.key === "POST /api/sources/jikan/test"),
    ).toBe(true);
  });

  it("shows the provider's error text when the test fails", async () => {
    mockApi({
      ...auth,
      "GET /api/sources": { status: 200, body: [source()] },
      "POST /api/sources/jikan/test": {
        status: 200,
        body: {
          ok: false,
          latency_ms: 30000,
          error: "timed out after 30s",
          media_type: "anime",
        },
      },
    });
    renderApp("/settings/sources");
    await userEvent.click(
      (await screen.findAllByRole("button", { name: "Test Jikan" }))[0] as HTMLElement,
    );
    expect(
      await screen.findByText(/Not working: timed out after 30s/),
    ).toBeInTheDocument();
  });

  it("shows the rate limit message when testing too often", async () => {
    mockApi({
      ...auth,
      "GET /api/sources": { status: 200, body: [source()] },
      "POST /api/sources/jikan/test": {
        status: 429,
        body: {
          error: {
            code: "too_many_requests",
            message: "Tested too recently; try again in a few seconds",
          },
        },
      },
    });
    renderApp("/settings/sources");
    await userEvent.click(
      (await screen.findAllByRole("button", { name: "Test Jikan" }))[0] as HTMLElement,
    );
    expect(await screen.findByText(/Tested too recently/)).toBeInTheDocument();
  });

  it("groups sources by media type, in order, and skips empty types", async () => {
    mockApi({
      ...auth,
      "GET /api/sources": { status: 200, body: [source(), keyed, mangadex] },
    });
    renderApp("/settings/sources");
    await screen.findByRole("heading", { name: "Anime", level: 3 });
    const headings = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(headings).toEqual(["Anime", "Movies", "Series", "Manga"]);
    expect(screen.queryByRole("heading", { name: "Books" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Sources", level: 2 })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Refresh source data", level: 2 })).toBeInTheDocument();
    expect(within(group("Manga")).getByRole("heading", { name: "MangaDex", level: 4 })).toBeInTheDocument();
    expect(within(group("Movies")).queryByRole("heading", { name: "MangaDex", level: 4 })).not.toBeInTheDocument();
  });

  it("shows a shared source under each of its groups with one state", async () => {
    let enabled = true;
    const api = mockApi({
      ...auth,
      "GET /api/sources": () => ({
        status: 200,
        body: [source({ user_enabled: enabled, effective_enabled: enabled })],
      }),
      "PUT /api/sources/jikan": () => {
        enabled = false;
        return { status: 200, body: source({ user_enabled: false, effective_enabled: false }) };
      },
    });
    renderApp("/settings/sources");
    await screen.findByRole("heading", { name: "Anime", level: 3 });
    expect(within(group("Anime")).getByRole("switch", { name: "Use Jikan" })).toBeChecked();
    expect(within(group("Manga")).getByRole("switch", { name: "Use Jikan" })).toBeChecked();
    // Turn it off from the Manga group; the Anime row follows because the state is per source.
    await userEvent.click(within(group("Manga")).getByRole("switch", { name: "Use Jikan" }));
    await waitFor(() =>
      expect(within(group("Anime")).getByRole("switch", { name: "Use Jikan" })).not.toBeChecked(),
    );
    expect(within(group("Manga")).getByRole("switch", { name: "Use Jikan" })).not.toBeChecked();
    expect(api.calls.filter((c) => c.key === "PUT /api/sources/jikan")).toHaveLength(1);
  });

  it("has a Sources tab that is the current page on its route", async () => {
    mockApi({ ...auth, "GET /api/sources": { status: 200, body: [source()] } });
    renderApp("/settings/sources");
    const tabs = await screen.findByRole("navigation", { name: "Settings sections" });
    expect(within(tabs).getAllByRole("link").map((l) => l.textContent)).toEqual([
      "General",
      "Sources",
      "Automation",
      "Import / export",
      "Integrations",
    ]);
    expect(within(tabs).getByRole("link", { name: "Sources" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "General" })).not.toHaveAttribute("aria-current");
  });

  it("no longer shows sources on the General tab", async () => {
    mockApi({ ...auth, "GET /api/sources": { status: 200, body: [source()] } });
    renderApp("/settings/general");
    await screen.findByRole("heading", { name: "Display" });
    expect(screen.queryByRole("heading", { name: "Sources" })).not.toBeInTheDocument();
    expect(screen.queryByRole("switch", { name: "Use Jikan" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Refresh source data" })).not.toBeInTheDocument();
  });

  it("sends the old General #sources anchor to the Sources tab", async () => {
    mockApi({ ...auth, "GET /api/sources": { status: 200, body: [source()] } });
    const { router } = renderApp("/settings/general#sources");
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings/sources"));
  });

  it("lists Steam under Games, labelled as computer games, and tests it without a media type", async () => {
    const steam = source({ name: "steam", display_name: "Steam", media_types: [], discovery: [] });
    const api = mockApi({
      ...auth,
      "GET /api/sources": { status: 200, body: [source(), steam] },
      "POST /api/sources/steam/test": {
        status: 200,
        body: { ok: true, latency_ms: 80, error: null, media_type: null },
      },
    });
    renderApp("/settings/sources");
    await screen.findByRole("heading", { name: "Games", level: 3 });
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Anime", "Manga", "Games"]);
    expect(within(group("Games")).getByRole("heading", { name: "Steam", level: 4 })).toBeInTheDocument();
    expect(within(group("Games")).getByText("Computer games")).toBeInTheDocument();
    await userEvent.click(within(group("Games")).getByRole("button", { name: "Test Steam" }));
    expect(await screen.findByText(/Reachable: answered in 80 ms/)).toBeInTheDocument();
    expect(screen.queryByText(/search\)/)).toBeNull();
    expect(api.calls.some((c) => c.key === "POST /api/sources/steam/test")).toBe(true);
  });

  it("lays the Sources tab out for a phone", async () => {
    mockViewport({ narrow: true, touch: true });
    mockApi({
      ...auth,
      "GET /api/sources": { status: 200, body: [source(), keyed, mangadex] },
    });
    renderApp("/settings/sources");
    await screen.findByRole("heading", { name: "Anime", level: 3 });
    expect(document.documentElement.dataset.uiMode).toBe("mobile");
    expect(screen.getByRole("navigation", { name: "Settings sections" })).toBeInTheDocument();
    expect(within(group("Anime")).getByRole("switch", { name: "Use Jikan" })).toBeInTheDocument();
    expect(within(group("Movies")).getByRole("button", { name: "Test TMDB" })).toBeDisabled();
    expect(screen.getByRole("heading", { name: "Refresh source data", level: 2 })).toBeInTheDocument();
  });
});
