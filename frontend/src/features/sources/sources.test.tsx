import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Source } from "./api";
import { mockApi, renderApp, status, user } from "@/test/utils";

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

const row = (name: string) =>
  screen.getByText(name, { selector: "h3" }).closest("li") as HTMLElement;

describe("settings > sources", () => {
  it("lists every source with status, reason and a switch", async () => {
    mockApi({
      ...auth,
      "GET /api/sources": { status: 200, body: [source(), keyed] },
    });
    renderApp("/settings/general");
    expect(
      await screen.findByRole("heading", { name: "Settings" }),
    ).toBeInTheDocument();
    const jikan = within(await waitFor(() => row("Jikan")));
    expect(jikan.getByText("anime, manga · discovery")).toBeInTheDocument();
    expect(jikan.getByRole("switch", { name: "Use Jikan" })).toBeChecked();
    const tmdb = within(row("TMDB"));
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
    renderApp("/settings/general");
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
    renderApp("/settings/general");
    const toggle = await screen.findByRole("switch", { name: "Use Jikan" });
    await userEvent.click(toggle);
    await waitFor(() =>
      expect(
        screen.getByRole("switch", { name: "Use Jikan" }),
      ).not.toBeChecked(),
    );
    expect(
      api.calls.find((c) => c.key === "PUT /api/sources/jikan")?.body,
    ).toEqual({ enabled: false });
    expect(screen.getByText("Off for you")).toBeInTheDocument();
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
    renderApp("/settings/general");
    await userEvent.click(
      await screen.findByRole("switch", { name: "Use Jikan" }),
    );
    expect(await screen.findByText("database is locked")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole("switch", { name: "Use Jikan" })).toBeChecked(),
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
    renderApp("/settings/general");
    await userEvent.click(
      await screen.findByRole("button", { name: "Test Jikan" }),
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
    renderApp("/settings/general");
    await userEvent.click(
      await screen.findByRole("button", { name: "Test Jikan" }),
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
    renderApp("/settings/general");
    await userEvent.click(
      await screen.findByRole("button", { name: "Test Jikan" }),
    );
    expect(await screen.findByText(/Tested too recently/)).toBeInTheDocument();
  });
});
