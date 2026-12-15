import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentProps } from "react";
import { vi } from "vitest";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";
import { moved } from "./api";
import { clearPrefs, readPrefs, writePrefs } from "@/features/library/prefs";
import { SuggestList } from "./SuggestList";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

const summary = (
  id: number,
  title: string,
  type: "anime" | "manga" = "anime",
  units: number | null = 12,
) => ({
  id,
  media_type: type,
  format: null,
  title,
  original_title: title,
  release_status: "finished" as const,
  airing: false,
  unit_count: units,
  volume_count: null,
  cover_url: null,
  genres: [],
});

const entry = (
  id: number,
  mediaId: number,
  title: string,
  progress = 3,
  st: "current" | "completed" | "planning" = "current",
) => ({
  id,
  status: st,
  progress,
  progress_volumes: null,
  score: null,
  notes: null,
  repeat_count: 0,
  started_on: null,
  completed_on: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  media: summary(mediaId, title),
});

const member = (
  position: number,
  e: ReturnType<typeof entry>,
  label: string | null = null,
) => ({
  position,
  label,
  entry: e,
});

function group(over: Record<string, unknown> = {}) {
  const members = (over.members as ReturnType<typeof member>[] | undefined) ?? [
    member(0, entry(1, 11, "Show", 12, "completed"), "Season 1"),
    member(1, entry(2, 12, "Show 2", 3), "Season 2"),
    member(2, entry(3, 13, "Show: The Movie", 0, "planning"), "Movie"),
  ];
  return {
    id: 7,
    name: "Show Saga",
    cover_media_id: null,
    cover_url: null,
    member_count: members.length,
    completed_members: 1,
    completed_units: 15,
    total_units: 36,
    unknown_total_members: 0,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...over,
    members,
  };
}

const stats = {
  status: 200,
  body: {
    total: 4,
    by_status: {},
    by_type: {},
    mean_score: null,
    minutes_watched: 0,
    units_consumed: {},
  },
};

describe("moved", () => {
  it("moves an item and ignores out-of-range indexes", () => {
    expect(moved([1, 2, 3], 0, 2)).toEqual([2, 3, 1]);
    expect(moved([1, 2, 3], 2, 1)).toEqual([1, 3, 2]);
    expect(moved([1, 2, 3], 0, 5)).toEqual([1, 2, 3]);
  });
});

describe("library with groups", () => {
  const page = {
    status: 200,
    body: {
      items: [
        { kind: "group", group: group() },
        { kind: "entry", entry: entry(9, 99, "Loose Show", 1) },
      ],
      total: 2,
      limit: 24,
      offset: 0,
    },
  };

  it("shows a group as a section like a franchise: header with aggregate progress, members as entry cards", async () => {
    const { calls } = mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/groups/library": page,
    });
    renderApp("/watch/library?group=custom");
    const section = await screen.findByRole("region", {
      name: "Group Show Saga",
    });
    const heading = within(section).getByRole("heading", {
      name: /Show Saga/,
    });
    expect(heading).toHaveTextContent("3 entries");
    expect(
      within(heading).getByRole("link", { name: "Show Saga" }),
    ).toHaveAttribute("href", "/watch/groups/7");
    const bar = within(section).getByRole("progressbar", {
      name: "Progress of Show Saga",
    });
    expect(bar).toHaveAttribute("aria-valuenow", "15");
    expect(bar).toHaveAttribute("aria-valuemax", "36");
    // Members are normal entry cards, in group order, with their per-entry controls.
    const members = within(section).getByRole("list", {
      name: "Members of Show Saga",
    });
    const rows = within(members).getAllByRole("listitem");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("Show");
    expect(rows[2]).toHaveTextContent("Show: The Movie");
    expect(
      within(rows[1]!).getByRole("link", { name: "Show 2" }),
    ).toHaveAttribute("href", "/watch/media/12");
    expect(
      within(rows[1]!).getByRole("button", {
        name: "Add one episode to Show 2",
      }),
    ).toBeInTheDocument();
    // Entries in no group show as usual, outside any section.
    const loose = screen.getByText("Loose Show");
    expect(section).not.toContainElement(loose);
    expect(
      screen.getByRole("button", { name: "Add one episode to Loose Show" }),
    ).toBeInTheDocument();
    expect(calls.some((c) => c.key === "GET /api/library")).toBe(false);
    expect(screen.getByText(/2 items$/)).toBeInTheDocument();
  });

  it("reads 'N of M entries match' when filters hide some members", async () => {
    mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/groups/library": () => ({
        status: 200,
        body: {
          items: [
            {
              kind: "group",
              group: group({
                member_count: 5,
                members: [member(0, entry(1, 11, "Show", 12, "completed"))],
              }),
            },
          ],
          total: 1,
          limit: 24,
          offset: 0,
        },
      }),
    });
    renderApp("/watch/library?group=custom&status=completed");
    const section = await screen.findByRole("region", {
      name: "Group Show Saga",
    });
    expect(
      within(section).getByRole("heading", { name: /1 of 5 entries match/ }),
    ).toBeInTheDocument();
    expect(within(section).getAllByRole("listitem")).toHaveLength(1);
  });

  it("badges each member with its own behind count", async () => {
    const withBehind = (e: ReturnType<typeof entry>, behind: number) => ({
      ...e,
      behind,
    });
    const members = [
      member(0, withBehind(entry(1, 11, "Show"), 2), "Season 1"),
      member(1, withBehind(entry(2, 12, "Show 2"), 3), "Season 2"),
      member(2, withBehind(entry(3, 13, "Show 3", 0, "planning"), 5), "Movie"),
    ];
    mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/groups/library": () => ({
        status: 200,
        body: {
          items: [{ kind: "group", group: group({ members }) }],
          total: 1,
          limit: 24,
          offset: 0,
        },
      }),
    });
    renderApp("/watch/library?group=custom");
    const section = await screen.findByRole("region", {
      name: "Group Show Saga",
    });
    expect(
      within(section)
        .getAllByTestId("behind-badge")
        .map((b) => b.textContent),
    ).toEqual(["2 behind", "3 behind"]);
  });

  it("is the default view: groups collapse with no group param, and users without groups see a plain library", async () => {
    clearPrefs();
    const { calls } = mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/groups/library": page,
    });
    const { router, unmount } = renderApp("/watch/library");
    await screen.findByRole("region", { name: "Group Show Saga" });
    expect(calls.some((c) => c.key === "GET /api/library")).toBe(false);
    expect(router.state.location.search).toBe("");
    expect(screen.getByRole("button", { name: "My groups" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    unmount();

    const plain = {
      status: 200,
      body: {
        items: [{ kind: "entry", entry: entry(9, 99, "Loose Show", 1) }],
        total: 1,
        limit: 24,
        offset: 0,
      },
    };
    mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/groups/library": plain,
    });
    renderApp("/watch/library");
    expect(await screen.findByText("Loose Show")).toBeInTheDocument();
    expect(screen.queryByText("Group")).toBeNull();
    expect(screen.getByText(/1 entry$/)).toBeInTheDocument();
  });

  it("opts out with the toggle, remembers it and keeps the URL clean", async () => {
    clearPrefs();
    mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/library": {
        status: 200,
        body: {
          items: [entry(9, 99, "Loose Show", 1)],
          total: 1,
          limit: 24,
          offset: 0,
        },
      },
      "GET /api/groups/library": page,
    });
    const { router, unmount } = renderApp("/watch/library");
    await userEvent.click(
      await screen.findByRole("button", { name: "My groups" }),
    );
    await screen.findByRole("list", { name: "Library entries" });
    expect(
      screen.queryByRole("region", { name: "Group Show Saga" }),
    ).toBeNull();
    expect(router.state.location.search).toBe("");
    expect(readPrefs().group).toBe("none");
    unmount();
    // A later visit stays ungrouped; a bookmarked group=custom still wins.
    renderApp("/watch/library");
    await screen.findByRole("list", { name: "Library entries" });
    expect(screen.getByRole("button", { name: "My groups" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("honours explicit URLs and keeps franchise exclusive with groups", async () => {
    writePrefs({ group: "franchise" });
    mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/library/franchises": {
        status: 200,
        body: { items: [], total: 0, limit: 24, offset: 0 },
      },
      "GET /api/groups/library": page,
    });
    const { router } = renderApp("/watch/library?group=custom");
    await screen.findByRole("region", { name: "Group Show Saga" });
    expect(screen.getByRole("button", { name: "My groups" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(
      screen.getByRole("button", { name: "Group by franchise" }),
    ).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(
      screen.getByRole("button", { name: "Group by franchise" }),
    );
    await screen.findByText("Your library is empty.");
    expect(readPrefs().group).toBe("franchise");
    expect(router.state.location.search).toBe("");
    expect(screen.getByRole("button", { name: "My groups" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("group=none in the URL turns grouping off without touching the saved choice", async () => {
    clearPrefs();
    const { calls } = mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/library": {
        status: 200,
        body: {
          items: [entry(9, 99, "Loose Show", 1)],
          total: 1,
          limit: 24,
          offset: 0,
        },
      },
    });
    renderApp("/watch/library?group=none");
    await screen.findByRole("list", { name: "Library entries" });
    expect(calls.some((c) => c.key === "GET /api/groups/library")).toBe(false);
    expect(document.cookie).not.toContain("lumtracker_library=");
  });
});

describe("group member editing", () => {
  const pageOf = (g: unknown) => ({
    status: 200,
    body: {
      items: [{ kind: "group", group: g }],
      total: 1,
      limit: 24,
      offset: 0,
    },
  });

  it("shows a progress bar per member in the group section and edits entries in place", async () => {
    let g = group();
    const { calls } = mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/groups/library": () => pageOf(g),
      "PATCH /api/library/2": (req) => {
        void req;
        g = group({
          completed_units: 16,
          members: [
            member(0, entry(1, 11, "Show", 12, "completed"), "Season 1"),
            member(1, entry(2, 12, "Show 2", 4), "Season 2"),
            member(2, entry(3, 13, "Show: The Movie", 0, "planning"), "Movie"),
          ],
        });
        return { status: 200, body: entry(2, 12, "Show 2", 4) };
      },
    });
    renderApp("/watch/library?group=custom");
    const card = await screen.findByRole("region", {
      name: "Group Show Saga",
    });
    for (const t of ["Show", "Show 2", "Show: The Movie"]) {
      expect(
        within(card).getByRole("progressbar", { name: `Progress for ${t}` }),
      ).toBeInTheDocument();
    }
    expect(
      within(card).getByRole("progressbar", { name: "Progress for Show 2" }),
    ).toHaveAttribute("aria-valuenow", "3");
    expect(
      within(card).getByRole("progressbar", { name: "Progress of Show Saga" }),
    ).toHaveAttribute("aria-valuenow", "15");

    await userEvent.click(
      within(card).getByRole("button", { name: "Add one episode to Show 2" }),
    );
    await waitFor(() =>
      expect(
        within(card).getByRole("progressbar", {
          name: "Progress of Show Saga",
        }),
      ).toHaveAttribute("aria-valuenow", "16"),
    );
    expect(calls.find((c) => c.key === "PATCH /api/library/2")?.body).toEqual({
      progress: 4,
    });
    expect(
      within(card).getByRole("progressbar", { name: "Progress for Show 2" }),
    ).toHaveAttribute("aria-valuenow", "4");
    expect(
      within(card).getByRole("link", { name: "Show 2" }),
    ).toHaveAttribute("href", "/watch/media/12");
  });

  it("changes status, score and progress from a member card", async () => {
    const { calls } = mockApi({
      ...auth,
      "GET /api/library/stats": stats,
      "GET /api/groups/library": pageOf(group()),
      "PATCH /api/library/2": { status: 200, body: entry(2, 12, "Show 2") },
    });
    renderApp("/watch/library?group=custom");
    const card = await screen.findByRole("region", {
      name: "Group Show Saga",
    });
    await userEvent.selectOptions(
      within(card).getByLabelText("Status for Show 2"),
      "completed",
    );
    await userEvent.selectOptions(
      within(card).getByLabelText("Score for Show 2"),
      "7.5",
    );
    await userEvent.click(
      within(card).getByRole("button", { name: "Add one episode to Show 2" }),
    );
    const bodies = calls
      .filter((c) => c.key === "PATCH /api/library/2")
      .map((c) => c.body);
    expect(bodies).toEqual([
      { status: "completed" },
      { score: 75 },
      { progress: 4 },
    ]);
  });

  it("shows progress bars and edits entries on the group page", async () => {
    let g = group();
    const { calls } = mockApi({
      ...auth,
      "GET /api/groups/7": () => ({ status: 200, body: g }),
      "PATCH /api/library/3": () => {
        g = group({
          completed_units: 15,
          members: [
            member(0, entry(1, 11, "Show", 12, "completed"), "Season 1"),
            member(1, entry(2, 12, "Show 2", 3), "Season 2"),
            member(2, entry(3, 13, "Show: The Movie", 0, "current"), "Movie"),
          ],
        });
        return {
          status: 200,
          body: entry(3, 13, "Show: The Movie", 0, "current"),
        };
      },
    });
    renderApp("/watch/groups/7");
    const list = await screen.findByRole("list", { name: "Group members" });
    expect(within(list).getAllByRole("progressbar")).toHaveLength(3);
    await userEvent.selectOptions(
      within(list).getByLabelText("Status for Show: The Movie"),
      "current",
    );
    expect(calls.find((c) => c.key === "PATCH /api/library/3")?.body).toEqual({
      status: "current",
    });
    await waitFor(() =>
      expect(
        within(list).getByLabelText("Status for Show: The Movie"),
      ).toHaveValue("current"),
    );
  });
});

describe("groups page", () => {
  it("lists only the groups that have members of the module", async () => {
    const manga = group({ id: 9, name: "Berserk Saga", members: [member(0, { ...entry(5, 15, "Berserk"), media: summary(15, "Berserk", "manga") })] });
    mockApi({
      ...auth,
      "GET /api/groups": { status: 200, body: { items: [group(), manga, group({ id: 10, name: "Empty", members: [] })] } },
    });
    const first = renderApp("/watch/groups");
    const watch = await screen.findByRole("list", { name: "Groups" });
    expect(within(watch).getAllByRole("link").map((l) => l.textContent)).toEqual(["Empty", "Show Saga"]);
    first.unmount();
    renderApp("/read/groups");
    const read = await screen.findByRole("list", { name: "Groups" });
    expect(within(read).getAllByRole("link").map((l) => l.textContent)).toEqual(["Berserk Saga", "Empty"]);
    expect(within(read).getByRole("link", { name: "Berserk Saga" })).toHaveAttribute("href", "/read/groups/9");
  });

  it("lists groups and creates one", async () => {
    const { calls } = mockApi({
      ...auth,
      "GET /api/groups": { status: 200, body: { items: [group()] } },
      "POST /api/groups": {
        status: 201,
        body: group({ id: 8, name: "Fresh", members: [] }),
      },
      "GET /api/groups/8": {
        status: 200,
        body: group({ id: 8, name: "Fresh", members: [] }),
      },
    });
    const { router } = renderApp("/watch/groups");
    const list = await screen.findByRole("list", { name: "Groups" });
    expect(
      within(list).getByRole("link", { name: "Show Saga" }),
    ).toHaveAttribute("href", "/watch/groups/7");
    await userEvent.type(screen.getByLabelText("New group name"), "Fresh");
    await userEvent.click(screen.getByRole("button", { name: "Create group" }));
    await waitFor(() =>
      expect(router.state.location.pathname).toBe("/watch/groups/8"),
    );
    expect(calls.find((c) => c.key === "POST /api/groups")?.body).toEqual({
      name: "Fresh",
    });
    expect(await screen.findByText(/This group is empty/)).toBeInTheDocument();
  });
});

describe("groups page sorting", () => {
  const items = [
    group({
      id: 1,
      name: "Beta",
      member_count: 2,
      completed_units: 5,
      total_units: 10,
      updated_at: "2026-01-02T00:00:00Z",
    }),
    group({
      id: 2,
      name: "alpha",
      member_count: 5,
      completed_units: 1,
      total_units: 10,
      updated_at: "2026-03-01T00:00:00Z",
    }),
    group({
      id: 3,
      name: "Gamma",
      member_count: 3,
      completed_units: 9,
      total_units: 10,
      updated_at: "2026-02-01T00:00:00Z",
    }),
  ];
  const names = (list: HTMLElement) =>
    within(list)
      .getAllByRole("link")
      .map((a) => a.textContent);

  it("sorts by name by default and by the chosen key, kept in the URL", async () => {
    mockApi({ ...auth, "GET /api/groups": { status: 200, body: { items } } });
    const { router } = renderApp("/watch/groups");
    const list = await screen.findByRole("list", { name: "Groups" });
    expect(names(list)).toEqual(["alpha", "Beta", "Gamma"]);
    const pick = screen.getByLabelText("Sort groups");
    await userEvent.selectOptions(pick, "progress");
    expect(names(list)).toEqual(["Gamma", "Beta", "alpha"]);
    expect(router.state.location.search).toBe("?sort=progress");
    await userEvent.selectOptions(pick, "progress_asc");
    expect(names(list)).toEqual(["alpha", "Beta", "Gamma"]);
    await userEvent.selectOptions(pick, "size");
    expect(names(list)).toEqual(["alpha", "Gamma", "Beta"]);
    await userEvent.selectOptions(pick, "updated");
    expect(names(list)).toEqual(["alpha", "Gamma", "Beta"]);
    await userEvent.selectOptions(pick, "name");
    expect(router.state.location.search).toBe("");
  });

  it("honours ?sort= on load and ignores unknown values", async () => {
    mockApi({ ...auth, "GET /api/groups": { status: 200, body: { items } } });
    renderApp("/watch/groups?sort=size");
    const list = await screen.findByRole("list", { name: "Groups" });
    expect(names(list)).toEqual(["alpha", "Gamma", "Beta"]);
  });
});

describe("group manager", () => {
  function setup() {
    const state = { current: group() };
    const reply = (): Mocked => ({ status: 200, body: state.current });
    const api = mockApi({
      ...auth,
      "GET /api/groups": () => ({
        status: 200,
        body: { items: [state.current] },
      }),
      "GET /api/groups/7": reply,
      "PUT /api/groups/7/order": reply,
      "PATCH /api/groups/7/members/2": reply,
      "PATCH /api/groups/7": reply,
      "DELETE /api/groups/7/members/3": reply,
      "DELETE /api/groups/7": { status: 204 },
      "POST /api/groups/7/members": reply,
      "GET /api/library": {
        status: 200,
        body: {
          items: [entry(20, 30, "Spinoff"), entry(1, 11, "Show", 12)],
          total: 2,
          limit: 12,
          offset: 0,
        },
      },
      "POST /api/groups/suggest": {
        status: 200,
        body: {
          media_id: 11,
          candidates: [
            {
              entry: entry(1, 11, "Show"),
              group_id: 7,
              suggested_label: "Season 1",
            },
            {
              entry: entry(20, 30, "Spinoff"),
              group_id: null,
              suggested_label: "OVA",
            },
          ],
        },
      },
    });
    return { ...api, state };
  }

  it("reorders with the arrow buttons and sends the full order", async () => {
    const { calls } = setup();
    renderApp("/watch/groups/7");
    await screen.findByRole("heading", { name: "Show Saga" });
    await userEvent.click(
      screen.getByRole("button", { name: "Move Show down" }),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.key === "PUT /api/groups/7/order")).toBe(true),
    );
    expect(
      calls.find((c) => c.key === "PUT /api/groups/7/order")?.body,
    ).toEqual({ entry_ids: [2, 1, 3] });
    expect(screen.getByRole("button", { name: "Move Show up" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Move Show: The Movie down" }),
    ).toBeDisabled();
  });

  it("hides completed entries with a toggle kept in the URL", async () => {
    const { calls } = setup();
    const { router } = renderApp("/watch/groups/7");
    const list = await screen.findByRole("list", { name: "Group members" });
    expect(within(list).getByText("Show")).toBeInTheDocument();
    const toggle = screen.getByRole("button", { name: "Hide completed" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(toggle);
    expect(
      within(list).queryByRole("link", { name: "Show" }),
    ).not.toBeInTheDocument();
    expect(
      within(list).getByRole("link", { name: "Show 2" }),
    ).toBeInTheDocument();
    expect(screen.getByText("1 completed entry hidden")).toBeInTheDocument();
    expect(router.state.location.search).toBe("?hide=completed");
    // Numbering and ordering still refer to the full list: Show 2 is the second member.
    expect(within(list).getByText("2.")).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Move Show 2 down" }),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.key === "PUT /api/groups/7/order")).toBe(true),
    );
    expect(
      calls.find((c) => c.key === "PUT /api/groups/7/order")?.body,
    ).toEqual({
      entry_ids: [1, 3, 2],
    });
    // Moving up from the first visible row is not possible even though a hidden row precedes it.
    expect(
      screen.queryByRole("button", { name: "Move Show up" }),
    ).not.toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Show completed" }),
    );
    expect(
      await within(list).findByRole("link", { name: "Show" }),
    ).toBeInTheDocument();
    expect(router.state.location.search).toBe("");
  });

  it("honours ?hide=completed on load", async () => {
    setup();
    renderApp("/watch/groups/7?hide=completed");
    const list = await screen.findByRole("list", { name: "Group members" });
    expect(
      within(list).queryByRole("link", { name: "Show" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Show completed" }),
    ).toHaveAttribute("aria-pressed", "true");
  });

  it("edits a label on blur and removes a member", async () => {
    const { calls } = setup();
    renderApp("/watch/groups/7");
    const input = await screen.findByLabelText("Label for Show 2");
    await userEvent.clear(input);
    await userEvent.type(input, "Part Two");
    await userEvent.tab();
    await waitFor(() =>
      expect(calls.some((c) => c.key === "PATCH /api/groups/7/members/2")).toBe(
        true,
      ),
    );
    expect(
      calls.find((c) => c.key === "PATCH /api/groups/7/members/2")?.body,
    ).toEqual({ label: "Part Two" });
    await userEvent.click(
      screen.getByRole("button", {
        name: "Remove Show: The Movie from the group",
      }),
    );
    await waitFor(() =>
      expect(
        calls.some((c) => c.key === "DELETE /api/groups/7/members/3"),
      ).toBe(true),
    );
  });

  it("renames the group", async () => {
    const { calls } = setup();
    renderApp("/watch/groups/7");
    await userEvent.click(
      await screen.findByRole("button", { name: "Rename" }),
    );
    const input = screen.getByLabelText("Group name");
    await userEvent.clear(input);
    await userEvent.type(input, "Saga");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(calls.some((c) => c.key === "PATCH /api/groups/7")).toBe(true),
    );
    expect(calls.find((c) => c.key === "PATCH /api/groups/7")?.body).toEqual({
      name: "Saga",
    });
  });

  it("deletes the group after confirming", async () => {
    const { calls } = setup();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const { router } = renderApp("/watch/groups/7");
    await userEvent.click(
      await screen.findByRole("button", { name: "Delete group" }),
    );
    expect(confirm).toHaveBeenCalled();
    await waitFor(() =>
      expect(calls.some((c) => c.key === "DELETE /api/groups/7")).toBe(true),
    );
    await waitFor(() => expect(router.state.location.pathname).toBe("/watch/groups"));
    confirm.mockRestore();
  });

  it("searches the library and adds an entry that is in no group", async () => {
    const { calls } = setup();
    renderApp("/watch/groups/7");
    await userEvent.type(
      await screen.findByLabelText("Search your library"),
      "spin",
    );
    const results = await screen.findByRole("list", { name: "Search results" });
    expect(
      within(results).getByRole("button", { name: "Add Show" }),
    ).toBeDisabled(); // already in Show Saga
    await userEvent.click(
      within(results).getByRole("button", { name: "Add Spinoff" }),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.key === "POST /api/groups/7/members")).toBe(
        true,
      ),
    );
    expect(
      calls.find((c) => c.key === "POST /api/groups/7/members")?.body,
    ).toEqual({ entry_id: 20 });
  });

  it("adds franchise suggestions that are not members yet", async () => {
    const { calls } = setup();
    renderApp("/watch/groups/7");
    await userEvent.click(
      await screen.findByRole("button", { name: "Suggest from franchise" }),
    );
    const list = await screen.findByRole("list", { name: "Suggested members" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(1); // current members are left out
    expect(screen.getByLabelText("Label for Spinoff")).toHaveValue("OVA");
    await userEvent.click(screen.getByRole("button", { name: "Add selected" }));
    await waitFor(() =>
      expect(calls.some((c) => c.key === "POST /api/groups/7/members")).toBe(
        true,
      ),
    );
    expect(
      calls.find((c) => c.key === "POST /api/groups/7/members")?.body,
    ).toEqual({
      entry_id: 20,
      label: "OVA",
    });
  });

  it("shows a not-found page for an unknown group", async () => {
    mockApi({
      ...auth,
      "GET /api/groups/99": {
        status: 404,
        body: { error: { code: "not_found", message: "Group not found" } },
      },
    });
    renderApp("/watch/groups/99");
    expect(
      await screen.findByRole("heading", { name: "Group not found" }),
    ).toBeInTheDocument();
  });
});

describe("SuggestList", () => {
  const suggestion: ComponentProps<typeof SuggestList>["suggestion"] = {
    media_id: 11,
    candidates: [
      {
        entry: entry(1, 11, "Show"),
        group_id: null,
        suggested_label: "Season 1",
      },
      {
        entry: entry(2, 12, "Show 2"),
        group_id: 4,
        suggested_label: "Season 2",
      },
      { entry: entry(3, 13, "Movie"), group_id: null, suggested_label: null },
    ],
  };

  it("preselects free entries, disables taken ones and returns picks with labels", async () => {
    const onConfirm = vi.fn();
    render(
      <SuggestList
        suggestion={suggestion}
        confirmLabel="Go"
        onConfirm={onConfirm}
      />,
    );
    expect(screen.getByLabelText("Include Show 2")).toBeDisabled();
    expect(screen.getByLabelText("Include Show 2")).not.toBeChecked();
    await userEvent.click(screen.getByLabelText("Include Movie"));
    await userEvent.type(screen.getByLabelText("Label for Show"), " A");
    await userEvent.click(screen.getByRole("button", { name: "Go" }));
    expect(onConfirm).toHaveBeenCalledWith([
      { entry_id: 1, label: "Season 1 A" },
    ]);
  });

  it("says so when the franchise has nothing in the library", () => {
    render(
      <SuggestList
        suggestion={{ media_id: 1, candidates: [] }}
        confirmLabel="Go"
        onConfirm={vi.fn()}
      />,
    );
    expect(screen.getByText(/No related works/)).toBeInTheDocument();
  });
});

describe("media page groups panel", () => {
  const media = (entryId: number | null) => ({
    ...summary(12, "Show 2"),
    description: null,
    start_date: null,
    end_date: null,
    season: null,
    season_year: null,
    unit_duration_minutes: 24,
    country_of_origin: null,
    is_adult: false,
    average_score: null,
    metadata_refreshed_at: null,
    units_refreshed_at: null,
    titles: [],
    tags: [],
    credits: [],
    images: [],
    external_ids: [],
    units: [],
    relations: [],
    library_entry_id: entryId,
  });
  const base = (entryId: number | null) => ({
    ...auth,
    "GET /api/media/12": { status: 200, body: media(entryId) },
    "GET /api/media/12/franchise": {
      status: 404,
      body: { error: { code: "not_found", message: "x" } },
    },
    "GET /api/library/2": {
      status: 200,
      body: { ...entry(2, 12, "Show 2"), completed_unit_ids: [] },
    },
    "GET /api/integrations/media/12": { status: 200, body: [] },
    "GET /api/media/12/similar": { status: 200, body: { items: [] } },
  });

  it("shows the group the item is in with its label, linking to it", async () => {
    mockApi({
      ...base(2),
      "GET /api/groups": { status: 200, body: { items: [group()] } },
    });
    renderApp("/watch/media/12");
    const panel = await screen.findByRole("region", { name: "Groups" });
    const link = within(panel).getByRole("link", { name: "Show Saga" });
    expect(link).toHaveAttribute("href", "/watch/groups/7");
    expect(panel).toHaveTextContent("“Season 2”");
    expect(panel).toHaveTextContent("2 of 3");
  });

  it("offers to add an ungrouped item to a group or create one from the franchise", async () => {
    const { calls } = mockApi({
      ...base(2),
      "GET /api/groups": {
        status: 200,
        body: { items: [group({ members: [] })] },
      },
      "POST /api/groups/7/members": { status: 201, body: group() },
      "POST /api/groups/suggest": {
        status: 200,
        body: {
          media_id: 12,
          candidates: [
            {
              entry: entry(1, 11, "Show"),
              group_id: null,
              suggested_label: "Season 1",
            },
            {
              entry: entry(2, 12, "Show 2"),
              group_id: null,
              suggested_label: "Season 2",
            },
          ],
        },
      },
      "POST /api/groups": { status: 201, body: group() },
    });
    renderApp("/watch/media/12");
    const panel = await screen.findByRole("region", { name: "Groups" });
    expect(panel).toHaveTextContent("Not in a group.");
    await userEvent.selectOptions(
      within(panel).getByLabelText("Existing group"),
      "Show Saga",
    );
    await userEvent.click(
      within(panel).getByRole("button", { name: "Add to group" }),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.key === "POST /api/groups/7/members")).toBe(
        true,
      ),
    );
    expect(
      calls.find((c) => c.key === "POST /api/groups/7/members")?.body,
    ).toEqual({ entry_id: 2 });

    await userEvent.click(
      within(panel).getByRole("button", { name: "Suggest from franchise" }),
    );
    await within(panel).findByRole("list", { name: "Suggested members" });
    await userEvent.click(
      within(panel).getByRole("button", { name: "Create group from selected" }),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.key === "POST /api/groups")).toBe(true),
    );
    expect(calls.find((c) => c.key === "POST /api/groups")?.body).toEqual({
      name: "Show",
      members: [
        { entry_id: 1, label: "Season 1" },
        { entry_id: 2, label: "Season 2" },
      ],
    });
  });

  it("is hidden when the item is not in the library", async () => {
    mockApi({
      ...base(null),
      "GET /api/groups": { status: 200, body: { items: [] } },
    });
    renderApp("/watch/media/12");
    await screen.findByRole("heading", { name: "Show 2" });
    expect(screen.queryByRole("region", { name: "Groups" })).toBeNull();
  });
});
