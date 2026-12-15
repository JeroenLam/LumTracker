import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { writePrefs } from "@/features/library/prefs";
import { mockApi, renderApp, status, user } from "@/test/utils";
import { getQueue, resetQueueCache } from "./offlineQueue";
import { setUnreachable } from "./useOnline";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const entry = {
  id: 5,
  status: "current",
  progress: 3,
  progress_volumes: null,
  score: null,
  notes: null,
  repeat_count: 0,
  started_on: null,
  completed_on: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  media: {
    id: 105,
    title: "Frieren",
    media_type: "anime",
    cover_url: null,
    genres: [],
    format: null,
    release_status: "releasing",
    unit_count: 12,
    volume_count: null,
  },
};
const stats = {
  status: 200,
  body: {
    total: 1,
    by_status: { current: 1 },
    by_type: {},
    mean_score: null,
    minutes_watched: 0,
    units_consumed: {},
  },
};
const list = {
  status: 200,
  body: { items: [entry], total: 1, limit: 24, offset: 0 },
};

function setOnline(value: boolean) {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(value);
  act(() => void window.dispatchEvent(new Event(value ? "online" : "offline")));
}

beforeEach(() => {
  localStorage.clear();
  writePrefs({ group: "none" }); // plain list, not the default grouped view
  resetQueueCache();
});
afterEach(() => {
  vi.restoreAllMocks();
  setUnreachable(false);
  window.dispatchEvent(new Event("online")); // reset TanStack's online manager between tests
});

describe("offline library", () => {
  it("shows the banner, locks editing except +1, queues +1 and syncs after reconnecting", async () => {
    let patchBody: unknown;
    const { calls } = mockApi({
      ...auth,
      "GET /api/library": list,
      "GET /api/library/stats": stats,
      "PATCH /api/library/5": (req) => {
        patchBody = req;
        return { status: 200, body: { ...entry, progress: 4 } };
      },
    });
    const u = userEvent.setup();
    renderApp("/watch/library");
    await screen.findByText("Frieren");
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    setOnline(false);

    expect(await screen.findByText(/You are offline/)).toBeInTheDocument();
    expect(screen.getByLabelText("Status for Frieren")).toBeDisabled();
    expect(screen.getByLabelText("Score for Frieren")).toBeDisabled();

    await u.click(
      screen.getByRole("button", { name: "Add one episode to Frieren" }),
    );
    await waitFor(() =>
      expect(screen.getByTestId("progress")).toHaveTextContent("4 / 12"),
    );
    expect(getQueue().map((o) => [o.entryId, o.to, o.title])).toEqual([
      [5, 4, "Frieren"],
    ]);
    expect(calls.some((c) => c.key === "PATCH /api/library/5")).toBe(false); // no request offline
    expect(screen.getByText(/1 change queued/)).toBeInTheDocument();

    setOnline(true);
    await waitFor(() => expect(getQueue()).toEqual([]));
    expect(patchBody).toBeDefined();
    expect(calls.find((c) => c.key === "PATCH /api/library/5")?.body).toEqual({
      progress: 4,
    });
    await waitFor(() =>
      expect(screen.queryByText(/You are offline/)).not.toBeInTheDocument(),
    );
  });

  it("queues when the request fails with a network error while the browser claims to be online", async () => {
    mockApi({
      ...auth,
      "GET /api/library": list,
      "GET /api/library/stats": stats,
      "PATCH /api/library/5": () => {
        throw new TypeError("Failed to fetch");
      },
    });
    const u = userEvent.setup();
    renderApp("/watch/library");
    await screen.findByText("Frieren");
    await u.click(
      screen.getByRole("button", { name: "Add one episode to Frieren" }),
    );
    await waitFor(() => expect(getQueue()).toHaveLength(1));
    // A failed request marks the server unreachable even though navigator.onLine is still true.
    expect(await screen.findByText(/You are offline/)).toBeInTheDocument();
    expect(screen.getByLabelText("Status for Frieren")).toBeDisabled();
  });

  it("reports a rejected queued change and drops it", async () => {
    mockApi({
      ...auth,
      "GET /api/library": list,
      "GET /api/library/stats": stats,
      "PATCH /api/library/5": {
        status: 422,
        body: {
          error: {
            code: "validation_error",
            message: "Progress exceeds total",
          },
        },
      },
    });
    const u = userEvent.setup();
    renderApp("/watch/library");
    await screen.findByText("Frieren");
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    setOnline(false);
    await u.click(
      screen.getByRole("button", { name: "Add one episode to Frieren" }),
    );
    setOnline(true);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      'Could not sync "Frieren" (+1): Progress exceeds total',
    );
    expect(getQueue()).toEqual([]);
    await u.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText(/Could not sync/)).not.toBeInTheDocument();
  });
});

describe("install hint", () => {
  function promptEvent(outcome: "accepted" | "dismissed" = "accepted") {
    const e = new Event("beforeinstallprompt", { cancelable: true }) as Event &
      Record<string, unknown>;
    e.prompt = vi.fn(async () => {});
    e.userChoice = Promise.resolve({ outcome });
    return e;
  }

  it("appears on beforeinstallprompt, installs, and is dismissible for good", async () => {
    mockApi({
      ...auth,
      "GET /api/library": list,
      "GET /api/library/stats": stats,
    });
    const u = userEvent.setup();
    const { unmount } = renderApp("/watch/library");
    await screen.findByText("Frieren");
    expect(
      screen.queryByRole("region", { name: "Install app" }),
    ).not.toBeInTheDocument();

    const e = promptEvent();
    act(() => void window.dispatchEvent(e));
    expect(e.defaultPrevented).toBe(true);
    await u.click(await screen.findByRole("button", { name: "Install" }));
    expect(e.prompt).toHaveBeenCalled();
    await waitFor(() =>
      expect(
        screen.queryByRole("region", { name: "Install app" }),
      ).not.toBeInTheDocument(),
    );

    act(() => void window.dispatchEvent(promptEvent()));
    await u.click(await screen.findByRole("button", { name: "Not now" }));
    expect(
      screen.queryByRole("region", { name: "Install app" }),
    ).not.toBeInTheDocument();
    unmount();

    // Remembered across visits.
    mockApi({
      ...auth,
      "GET /api/library": list,
      "GET /api/library/stats": stats,
    });
    renderApp("/watch/library");
    await screen.findByText("Frieren");
    act(() => void window.dispatchEvent(promptEvent()));
    expect(
      screen.queryByRole("region", { name: "Install app" }),
    ).not.toBeInTheDocument();
  });
});
