import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { mockApi, renderApp, status, user } from "@/test/utils";
import { CalendarView } from "./CalendarView";
import { LAST_VISIT_KEY } from "./lastVisit";
import { addDays, dayKey, groupByDay, requestRange, resolveWeek, weekStart, type CalendarItem } from "./week";

const NOW = new Date("2030-01-09T12:00:00Z"); // a Wednesday; the week starts Monday 2030-01-07

function item(id: number, released_at: string, over: Partial<CalendarItem> = {}, mediaOver = {}): CalendarItem {
  return {
    unit_id: id,
    kind: "episode",
    season_number: 0,
    number: id,
    title: null,
    released_at,
    consumed: false,
    media: {
      id: 100 + id,
      title: `Show ${id}`,
      original_title: `Show ${id}`,
      media_type: "anime",
      format: null,
      release_status: "releasing",
      airing: true,
      unit_count: null,
      volume_count: null,
      cover_url: null,
      genres: [],
      ...mediaOver,
    },
    ...over,
  };
}

function Location() {
  return <div data-testid="loc">{useLocation().search}</div>;
}

function renderView(path = "/watch/calendar", timeZone = "UTC") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <CalendarView timeZone={timeZone} now={() => NOW} />
        <Location />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const emptyFeed = { status: 200, body: { groups: [], total_units: 0, latest: null } };

describe("week helpers", () => {
  it("finds Mondays and pads the request range", () => {
    expect(weekStart("2030-01-13")).toBe("2030-01-07"); // Sunday belongs to the previous Monday
    expect(weekStart("2030-01-07")).toBe("2030-01-07");
    expect(addDays("2030-01-01", -1)).toBe("2029-12-31");
    expect(requestRange("2030-01-07")).toEqual({ start: "2030-01-06", end: "2030-01-14" });
    expect(resolveWeek("garbage", "2030-01-09")).toBe("2030-01-07");
    expect(resolveWeek("2030-01-16", "2030-01-09")).toBe("2030-01-14");
  });

  it("assigns the same instant to different days depending on the time zone", () => {
    const at = "2030-01-07T23:30:00Z";
    expect(dayKey(at, "UTC")).toBe("2030-01-07");
    expect(dayKey(at, "Asia/Tokyo")).toBe("2030-01-08");
    expect(dayKey(at, "America/Los_Angeles")).toBe("2030-01-07");
    expect(dayKey("2030-01-07T03:00:00Z", "America/Los_Angeles")).toBe("2030-01-06");
  });

  it("groups per local day and drops items outside the week", () => {
    const items = [
      item(1, "2030-01-07T23:30:00Z"),
      item(2, "2030-01-07T03:00:00Z"),
      item(3, "2030-01-14T00:30:00Z"), // Monday in UTC and Tokyo, Sunday 16:30 in Los Angeles
    ];
    const tokyo = groupByDay(items, "2030-01-07", "Asia/Tokyo");
    expect(tokyo.map((g) => g.items.map((i) => i.unit_id))).toEqual([[2], [1], [], [], [], [], []]);
    const la = groupByDay(items, "2030-01-07", "America/Los_Angeles");
    expect(la.map((g) => g.items.map((i) => i.unit_id))).toEqual([[1], [], [], [], [], [], [3]]);
  });
});

describe("calendar view", () => {
  afterEach(() => window.localStorage.clear());

  it("shows releases on their local day, with consumed and upcoming markers and links", async () => {
    const api = mockApi({
      "GET /api/calendar": {
        status: 200,
        body: {
          start: "2030-01-06",
          end: "2030-01-14",
          items: [
            item(1, "2030-01-07T23:30:00Z", { consumed: true, title: "The start" }),
            item(2, "2030-01-08T10:00:00Z"),
            item(3, "2030-01-11T10:00:00Z", {}, { media_type: "manga" }),
          ],
        },
      },
      "GET /api/feed/new": emptyFeed,
    });
    renderView("/watch/calendar", "Asia/Tokyo");
    // Tokyo: item 1 moves to Tuesday 8 Jan, 08:30 local.
    const tuesday = (await screen.findByText("Show 1")).closest("li[data-day]") as HTMLElement;
    expect(tuesday.dataset.day).toBe("2030-01-08");
    expect(within(tuesday).getByText("Show 2")).toBeInTheDocument();
    expect(within(tuesday).getByText("Episode 1: The start")).toBeInTheDocument();
    expect(within(tuesday).getByText("Consumed")).toBeInTheDocument();
    expect(within(tuesday).getByText("Aired")).toBeInTheDocument();
    expect(screen.getByText("Upcoming")).toBeInTheDocument();
    expect(screen.getByText("Chapter 3")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Show 2" })).toHaveAttribute("href", "/watch/media/102");
    expect(screen.getByText(/Times shown in Asia\/Tokyo/)).toBeInTheDocument();
    const call = api.fetchMock.mock.calls.map((c) => String(c[0] instanceof Request ? c[0].url : c[0]));
    expect(call.find((u) => u.includes("/api/calendar"))).toContain("start=2030-01-06&end=2030-01-14");
  });

  it("navigates weeks and syncs ?week= with the URL", async () => {
    const api = mockApi({
      "GET /api/calendar": { status: 200, body: { start: "", end: "", items: [] } },
      "GET /api/feed/new": emptyFeed,
    });
    renderView();
    expect(await screen.findByText("No releases this week.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next week" }));
    expect(screen.getByTestId("loc")).toHaveTextContent("?week=2030-01-14");
    await userEvent.click(screen.getByRole("button", { name: "Previous week" }));
    await userEvent.click(screen.getByRole("button", { name: "Previous week" }));
    expect(screen.getByTestId("loc")).toHaveTextContent("?week=2029-12-31");
    await userEvent.click(screen.getByRole("button", { name: "Today" }));
    expect(screen.getByTestId("loc")).toHaveTextContent(/^$/);
    expect(api.calls.filter((c) => c.key === "GET /api/calendar").length).toBeGreaterThan(2);
  });

  it("filters by media type", async () => {
    mockApi({
      "GET /api/calendar": {
        status: 200,
        body: {
          start: "",
          end: "",
          items: [item(1, "2030-01-08T10:00:00Z"), item(2, "2030-01-08T11:00:00Z", {}, { media_type: "movie" })],
        },
      },
      "GET /api/feed/new": emptyFeed,
    });
    renderView();
    await screen.findByText("Show 1");
    await userEvent.click(screen.getByRole("button", { name: "Movies" }));
    expect(screen.queryByText("Show 1")).not.toBeInTheDocument();
    expect(screen.getByText("Show 2")).toBeInTheDocument();
    expect(screen.getByTestId("loc")).toHaveTextContent("type=movie");
    await userEvent.click(screen.getByRole("button", { name: "All" }));
    expect(screen.getByText("Show 1")).toBeInTheDocument();
  });

  it("shows an error state", async () => {
    mockApi({
      "GET /api/calendar": { status: 422, body: { detail: "range may span at most 62 days" } },
      "GET /api/feed/new": emptyFeed,
    });
    renderView();
    expect(await screen.findByText("range may span at most 62 days")).toBeInTheDocument();
  });

  it("shows a loading state while the calendar request is pending", async () => {
    mockApi({
      "GET /api/calendar": { status: 200, body: { start: "", end: "", items: [] } },
      "GET /api/feed/new": emptyFeed,
    });
    renderView();
    expect(screen.getByText("Loading calendar")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("Loading calendar")).not.toBeInTheDocument());
  });
});

describe("movies and series in the calendar", () => {
  it("labels seasons and films and offers them in the type filter", async () => {
    mockApi({
      "GET /api/calendar": {
        status: 200,
        body: {
          start: "2030-01-06",
          end: "2030-01-14",
          items: [
            item(1, "2030-01-08T10:00:00Z", { season_number: 2, number: 3, title: "Pilot" }, { media_type: "series" }),
            item(2, "2030-01-09T10:00:00Z", { kind: "movie", number: 1 }, { media_type: "movie", title: "Film" }),
          ],
        },
      },
      "GET /api/feed/new": {
        status: 200,
        body: {
          groups: [{ media: item(2, "x", {}, { media_type: "movie" }).media, kind: "movie", count: 1, first_number: 1, last_number: 1, announced_at: "2030-01-09T09:00:00Z" }],
          total_units: 1,
          latest: "2030-01-09T09:00:00Z",
        },
      },
    });
    renderView();
    expect(await screen.findByText("S2 Episode 3: Pilot")).toBeInTheDocument();
    expect(screen.getByText("Movie")).toBeInTheDocument();
    expect(screen.getByText("New release")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Movies" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Series" })).toBeInTheDocument();
  });
});

describe("new since last visit feed", () => {
  afterEach(() => window.localStorage.clear());
  const calendar = { "GET /api/calendar": { status: 200, body: { start: "", end: "", items: [] } } };
  const feed = {
    status: 200,
    body: {
      groups: [
        { media: item(1, "x").media, kind: "episode", count: 3, first_number: 5, last_number: 7, announced_at: "2030-01-09T09:00:00Z" },
        { media: item(2, "x", {}, { media_type: "manga" }).media, kind: "chapter", count: 1, first_number: 12, last_number: 12, announced_at: "2030-01-09T08:00:00Z" },
      ],
      total_units: 4,
      latest: "2030-01-09T09:00:00Z",
    },
  };

  it("queries the last seven days on first visit and marks all seen", async () => {
    const api = mockApi({ ...calendar, "GET /api/feed/new": feed });
    renderView();
    expect(await screen.findByText("3 new episodes (5–7)")).toBeInTheDocument();
    expect(screen.getByText("1 new chapter (12)")).toBeInTheDocument();
    const req = api.fetchMock.mock.calls
      .map((c) => (c[0] instanceof Request ? c[0].url : String(c[0])))
      .find((u) => u.includes("/api/feed/new"));
    expect(new URL(req ?? "").searchParams.get("since")).toBe("2030-01-02T12:00:00.000Z");
    expect(window.localStorage.getItem(LAST_VISIT_KEY)).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Mark all seen" }));
    expect(window.localStorage.getItem(LAST_VISIT_KEY)).toBe("2030-01-09T09:00:00Z");
    expect(screen.getByText("All caught up.")).toBeInTheDocument();
    expect(screen.queryByText("3 new episodes (5–7)")).not.toBeInTheDocument();
  });

  it("uses the stored last visit and shows nothing when there is nothing new", async () => {
    window.localStorage.setItem(LAST_VISIT_KEY, "2030-01-08T00:00:00Z");
    const api = mockApi({ ...calendar, "GET /api/feed/new": emptyFeed });
    renderView();
    expect(await screen.findByText("Nothing new.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mark all seen" })).toBeDisabled();
    const req = api.fetchMock.mock.calls
      .map((c) => (c[0] instanceof Request ? c[0].url : String(c[0])))
      .find((u) => u.includes("/api/feed/new"));
    expect(new URL(req ?? "").searchParams.get("since")).toBe("2030-01-08T00:00:00Z");
  });

  it("ignores a corrupt stored value", async () => {
    window.localStorage.setItem(LAST_VISIT_KEY, "garbage");
    const api = mockApi({ ...calendar, "GET /api/feed/new": emptyFeed });
    renderView();
    await screen.findByText("Nothing new.");
    const req = api.fetchMock.mock.calls
      .map((c) => (c[0] instanceof Request ? c[0].url : String(c[0])))
      .find((u) => u.includes("/api/feed/new"));
    expect(new URL(req ?? "").searchParams.get("since")).toBe("2030-01-02T12:00:00.000Z");
  });

  it("shows an error when the feed fails", async () => {
    mockApi({ ...calendar, "GET /api/feed/new": { status: 500, body: { error: { code: "x", message: "feed broke" } } } });
    renderView();
    expect(await screen.findByText("feed broke")).toBeInTheDocument();
  });
});

describe("calendar route", () => {
  it("is reachable from the navigation", async () => {
    mockApi({
      "GET /api/auth/status": status({ authenticated: true, user }),
      "GET /api/calendar": { status: 200, body: { start: "", end: "", items: [] } },
      "GET /api/feed/new": emptyFeed,
    });
    renderApp("/watch/calendar");
    expect(await screen.findByRole("heading", { name: "Calendar" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Calendar" }).length).toBeGreaterThan(0);
  });
});
