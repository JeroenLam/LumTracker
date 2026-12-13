import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";
import type { RefreshJob } from "./api";

const auth = {
  "GET /api/auth/status": status({ authenticated: true, user }),
  "GET /api/me/preferences": { status: 200, body: { title_language: "english" } },
  "GET /api/sources": { status: 200, body: [] },
};

function job(over: Partial<RefreshJob> = {}): RefreshJob {
  return {
    id: "j1",
    scope: "manga",
    state: "running",
    total: 10,
    processed: 4,
    updated: 3,
    unchanged: 1,
    failed: 0,
    errors: [],
    warnings: [],
    more_warnings: 0,
    error: null,
    created_at: "2026-12-01T00:00:00Z",
    started_at: "2026-12-01T00:00:00Z",
    finished_at: null,
    ...over,
  };
}

const ok = (body: unknown): Mocked => ({ status: 200, body });

async function openCard() {
  renderApp("/settings/general");
  return within(
    (await screen.findByRole("heading", { name: "Refresh source data" })).closest(
      "section",
    ) as HTMLElement,
  );
}

describe("settings > refresh source data", () => {
  it("starts a run for the chosen scope and shows progress, then the result", async () => {
    let polls = 0;
    const m = mockApi({
      ...auth,
      "GET /api/library/refresh": () => {
        polls += 1;
        if (polls === 1) return ok({ running: false, job: null });
        return polls < 4
          ? ok({ running: true, job: job() })
          : ok({
              running: false,
              job: job({ state: "done", processed: 10, updated: 8, unchanged: 1, failed: 1, errors: ["media 3: boom"], warnings: ["media 4: MangaUpdates: down"], finished_at: "2026-12-01T00:01:00Z" }),
            });
      },
      "POST /api/library/refresh": { status: 202, body: job({ processed: 0 }) },
      "GET /api/library": ok({ items: [], total: 0, limit: 50, offset: 0 }),
    });
    const card = await openCard();
    expect(card.getByText(/ignoring the normal refresh schedule/)).toBeInTheDocument();
    const select = card.getByLabelText("What to refresh");
    expect(select).toHaveValue("manga");
    const start = await waitFor(() => {
      const b = card.getByRole("button", { name: "Start refresh" });
      expect(b).toBeEnabled();
      return b;
    });
    await userEvent.selectOptions(select, "needs_update");
    await userEvent.click(start);
    expect(m.calls.find((c) => c.key === "POST /api/library/refresh")?.body).toEqual({
      scope: "needs_update",
    });
    expect(await card.findByRole("progressbar", { name: "Refresh progress" })).toHaveAttribute(
      "aria-valuenow",
      "0",
    );
    expect(card.getByRole("button", { name: "Refreshing…" })).toBeDisabled();
    expect(select).toBeDisabled();
    await waitFor(() => expect(card.getByText("Refresh finished")).toBeInTheDocument(), {
      timeout: 6000,
    });
    expect(card.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "10");
    const result = within(card.getByLabelText("Refresh result"));
    expect(result.getByText("Updated").nextSibling).toHaveTextContent("8");
    expect(result.getByText("Failed").nextSibling).toHaveTextContent("1");
    expect(card.getByText("media 3: boom")).toBeInTheDocument();
    expect(card.getByText(/Warnings \(1\)/)).toBeInTheDocument();
    expect(card.getByRole("button", { name: "Start refresh" })).toBeEnabled();
  }, 15000);

  it("picks up a run in progress on mount", async () => {
    mockApi({
      ...auth,
      "GET /api/library/refresh": ok({ running: true, job: job() }),
    });
    const card = await openCard();
    expect(await card.findByText("Refreshing…", { selector: "span" })).toBeInTheDocument();
    expect(card.getByText("4 / 10")).toBeInTheDocument();
    expect(card.getByRole("button", { name: "Refreshing…" })).toBeDisabled();
  });

  it("explains when another user's run blocks a new one", async () => {
    mockApi({ ...auth, "GET /api/library/refresh": ok({ running: true, job: null }) });
    const card = await openCard();
    expect(await card.findByText(/started by another user/)).toBeInTheDocument();
    expect(card.getByRole("button", { name: "Refreshing…" })).toBeDisabled();
  });

  it("shows the server's message when a start is refused", async () => {
    mockApi({
      ...auth,
      "GET /api/library/refresh": ok({ running: false, job: null }),
      "POST /api/library/refresh": {
        status: 409,
        body: { error: { code: "conflict", message: "A source data refresh is already running" } },
      },
    });
    const card = await openCard();
    const start = await waitFor(() => {
      const b = card.getByRole("button", { name: "Start refresh" });
      expect(b).toBeEnabled();
      return b;
    });
    await userEvent.click(start);
    expect(await card.findByRole("alert")).toHaveTextContent("already running");
  });

  it("reports a failed run", async () => {
    mockApi({
      ...auth,
      "GET /api/library/refresh": ok({
        running: false,
        job: job({ state: "failed", error: "unexpected error", finished_at: "2026-12-01T00:00:10Z" }),
      }),
    });
    const card = await openCard();
    expect(await card.findByText("Refresh failed")).toBeInTheDocument();
    expect(card.getByRole("alert")).toHaveTextContent("unexpected error");
  });
});
