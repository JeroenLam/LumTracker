import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { mockApi, renderApp, status, user } from "@/test/utils";
import { SeasonRows, SeasonsExpander } from "./SeasonRows";
import { orderedSeasons } from "./seasons";
import type { SeasonSummary } from "./api";

const season = (
  n: number,
  over: Partial<SeasonSummary> = {},
): SeasonSummary => ({
  season_number: n,
  unit_count: 10,
  completed_count: 0,
  state: "not_started",
  score: null,
  year: null,
  ...over,
});

const base = { id: 7, media: { title: "Dark" } };

function wrap(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>{ui}</QueryClientProvider>,
  );
}

describe("SeasonRows", () => {
  it("orders seasons ascending with specials last", () => {
    expect(
      orderedSeasons([season(0), season(2), season(1)]).map(
        (s) => s.season_number,
      ),
    ).toEqual([1, 2, 0]);
  });

  it("shows counts, state, score, year and labelled progress bars per season", () => {
    wrap(
      <SeasonRows
        entry={{
          ...base,
          seasons: [
            season(0, { unit_count: 2 }),
            season(1, {
              completed_count: 10,
              state: "completed",
              score: 85,
              year: 2017,
            }),
            season(2, { completed_count: 4, state: "watching" }),
          ],
        }}
      />,
    );
    const rows = within(
      screen.getByRole("list", { name: "Seasons of Dark" }),
    ).getAllByRole("listitem");
    expect(
      rows.map(
        (r) => within(r).getByText(/^(Season \d|Specials)$/).textContent,
      ),
    ).toEqual(["Season 1", "Season 2", "Specials"]);
    expect(within(rows[0]!).getByText("10 / 10 episodes")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("Completed")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("★ 8.5")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("2017")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("Watching")).toBeInTheDocument();
    expect(within(rows[2]!).getByText("Not started")).toBeInTheDocument();
    const bar = within(rows[1]!).getByRole("progressbar", {
      name: "Progress for Season 2 of Dark",
    });
    expect(bar).toHaveAttribute("aria-valuenow", "4");
    expect(bar).toHaveAttribute("aria-valuemax", "10");
  });

  it("marks a season watched or unwatched through the API", async () => {
    const api = mockApi({
      "POST /api/library/7/seasons/1/units": {
        status: 200,
        body: {
          changed: 10,
          entry: {
            id: 7,
            media: { id: 70 },
            seasons: [],
            completed_unit_ids: [],
          },
        },
      },
      "POST /api/library/7/seasons/2/units": {
        status: 200,
        body: {
          changed: 10,
          entry: {
            id: 7,
            media: { id: 70 },
            seasons: [],
            completed_unit_ids: [],
          },
        },
      },
    });
    wrap(
      <SeasonRows
        entry={{
          ...base,
          seasons: [
            season(1),
            season(2, { completed_count: 10, state: "completed" }),
          ],
        }}
      />,
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Mark Season 1 of Dark as watched" }),
    );
    await userEvent.click(
      screen.getByRole("button", {
        name: "Mark Season 2 of Dark as unwatched",
      }),
    );
    await waitFor(() =>
      expect(api.calls.filter((c) => c.key.startsWith("POST")).length).toBe(2),
    );
    expect(api.calls.map((c) => [c.key, c.body])).toEqual([
      ["POST /api/library/7/seasons/1/units", { completed: true }],
      ["POST /api/library/7/seasons/2/units", { completed: false }],
    ]);
  });

  it("disables the quick action while offline", () => {
    wrap(<SeasonRows entry={{ ...base, seasons: [season(1)] }} readOnly />);
    expect(
      screen.getByRole("button", { name: /Mark Season 1/ }),
    ).toBeDisabled();
  });
});

describe("SeasonsExpander", () => {
  it("renders nothing without seasons", () => {
    const { container } = wrap(
      <SeasonsExpander entry={{ ...base, seasons: [] }} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("is collapsed by default and toggles aria-expanded", async () => {
    wrap(<SeasonsExpander entry={{ ...base, seasons: [season(1)] }} />);
    const toggle = screen.getByRole("button", { name: "Show seasons of Dark" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByRole("list", { name: "Seasons of Dark" }),
    ).not.toBeInTheDocument();
    await userEvent.click(toggle);
    expect(
      screen.getByRole("button", { name: "Hide seasons of Dark" }),
    ).toHaveAttribute("aria-expanded", "true");
    expect(
      screen.getByRole("list", { name: "Seasons of Dark" }),
    ).toBeInTheDocument();
  });
});

describe("library integration", () => {
  const mk = (id: number, seasons: SeasonSummary[]) => ({
    id,
    status: "current",
    progress: 1,
    progress_volumes: null,
    score: null,
    notes: null,
    repeat_count: 0,
    started_on: null,
    completed_on: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    seasons,
    media: {
      id: 100 + id,
      title: `Show ${id}`,
      media_type: "series",
      cover_url: null,
      genres: [],
      format: null,
      release_status: "releasing",
      unit_count: 20,
      volume_count: null,
    },
  });

  it("offers the expander only on entries with seasons", async () => {
    mockApi({
      "GET /api/auth/status": status({ authenticated: true, user }),
      "GET /api/library": {
        status: 200,
        body: {
          items: [mk(1, [season(1), season(2)]), mk(2, [])],
          total: 2,
          limit: 24,
          offset: 0,
        },
      },
      "GET /api/library/stats": {
        status: 200,
        body: {
          total: 2,
          by_status: {},
          by_type: {},
          mean_score: null,
          minutes_watched: 0,
          units_consumed: {},
        },
      },
    });
    renderApp("/watch/library?group=0");
    await userEvent.click(
      await screen.findByRole("button", { name: "Show seasons of Show 1" }),
    );
    expect(screen.getByText("Season 2")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /seasons of Show 2/ }),
    ).not.toBeInTheDocument();
  });
});

describe("SeasonRows season names", () => {
  it("labels a named season with its number and name, and an unnamed one as Season N", () => {
    wrap(
      <SeasonRows
        entry={{
          ...base,
          seasons: [season(1, { season_name: "First Season Name" }), season(2)],
        }}
      />,
    );
    expect(screen.getByText("1 First Season Name")).toBeInTheDocument();
    expect(screen.getByText("Season 2")).toBeInTheDocument();
  });
});
