import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { mockApi, renderApp, status, user, type Mocked } from "@/test/utils";
import { ProgressStep } from "./ProgressStep";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

const item = (index: number, title: string) => ({
  index,
  title,
  media_type: "anime",
  refs: [{ provider: "mal", external_id: String(index) }],
});

const report = {
  source: "mal",
  total: 7,
  matched: [
    { ...item(0, "Cowboy Bebop"), media_id: 1, media_title: "Cowboy Bebop", library_entry_id: null },
    { ...item(1, "Frieren"), media_id: 2, media_title: "Frieren", library_entry_id: 9 },
  ],
  to_fetch: [{ ...item(2, "Odd Status"), provider: "jikan", external_id: "777" }],
  unmatched: [{ ...item(3, "Broken Entry"), reason: "missing or invalid anime id '0'" }],
  conflicts: [
    {
      ...item(1, "Frieren"),
      media_id: 2,
      media_title: "Frieren",
      library_entry_id: 9,
      changes: [{ field: "progress", current: 5, incoming: 12 }],
    },
  ],
  unchanged: 2,
  warnings: ["Odd Status: unknown status 'Binge', imported as planning"],
};

const counters = (processed: number, over = {}) => ({
  total: 4,
  processed,
  imported: processed,
  skipped: 0,
  unmatched: 0,
  failed: 0,
  ...over,
});

function job(state: string, processed: number, over: Record<string, unknown> = {}) {
  return {
    id: "job1",
    state,
    counters: counters(processed),
    report: null,
    error: null,
    created_at: "2030-01-01T00:00:00Z",
    started_at: null,
    finished_at: null,
    ...over,
  };
}

const finalReport = {
  source: "mal",
  total: 4,
  created: 2,
  updated: 1,
  skipped: 0,
  unmatched: 1,
  failed: 0,
  problems: [{ ...item(3, "Broken Entry"), outcome: "unmatched", reason: "not found at the provider" }],
  warnings: ["Frieren: progress 30 exceeds 28 units, clamped"],
};

function fileInput() {
  return screen.getByLabelText("File") as HTMLInputElement;
}

async function chooseFileAndPreview(name = "list.xml") {
  const u = userEvent.setup();
  await screen.findByRole("heading", { name: "Import" });
  await u.upload(fileInput(), new File(["<myanimelist/>"], name, { type: "text/xml" }));
  await u.click(screen.getByRole("button", { name: "Preview import" }));
  return u;
}

describe("export", () => {
  it("downloads the backup", async () => {
    const created = vi.fn(() => "blob:backup");
    const revoked = vi.fn();
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: created, revokeObjectURL: revoked }));
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const { calls } = mockApi({
      ...auth,
      "GET /api/export": {
        status: 200,
        body: { format: "lumtracker-backup", version: 1, exported_at: "2030-01-01T00:00:00Z", entries: [] },
      },
    });
    renderApp("/settings/import-export");
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Download backup" }));
    expect(await screen.findByText("Saved lumtracker-backup.json.")).toBeInTheDocument();
    expect(calls.map((c) => c.key)).toContain("GET /api/export");
    expect(created).toHaveBeenCalledOnce();
    expect(click).toHaveBeenCalledOnce();
    expect(revoked).toHaveBeenCalledWith("blob:backup");
  });

  it("shows an export failure", async () => {
    mockApi({
      ...auth,
      "GET /api/export": { status: 500, body: { error: { code: "x", message: "disk on fire" } } },
    });
    renderApp("/settings/import-export");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Download backup" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("disk on fire");
  });
});

describe("import wizard", () => {
  it("is reachable from the Settings tabs", async () => {
    mockApi(auth);
    renderApp("/settings/general");
    const tabs = await screen.findByRole("navigation", { name: "Settings sections" });
    expect(within(tabs).getByRole("link", { name: "Import / export" })).toHaveAttribute("href", "/settings/import-export");
  });

  it("walks from a MAL file through preview and options to the final report", async () => {
    let polls = 0;
    const { calls, fetchMock } = mockApi({
      ...auth,
      "POST /api/import/preview": { status: 200, body: report },
      "POST /api/import/commit": { status: 202, body: job("pending", 0) },
      "GET /api/import/jobs/job1": () => {
        polls += 1;
        if (polls === 1) return { status: 200, body: job("running", 1) };
        return {
          status: 200,
          body: job("done", 4, { counters: counters(4, { imported: 3, unmatched: 1 }), report: finalReport }),
        };
      },
      "GET /api/library": { status: 200, body: { items: [], total: 0, limit: 50, offset: 0 } },
    });
    renderApp("/settings/import-export");
    const u = await chooseFileAndPreview();

    // Preview: summary counts and the reviewable lists.
    const counts = await screen.findByLabelText("Preview summary");
    expect(within(counts).getByText("Entries").nextSibling).toHaveTextContent("7");
    expect(within(counts).getByText("To fetch").nextSibling).toHaveTextContent("1");
    expect(within(counts).getByText("Already in library").nextSibling).toHaveTextContent("3");
    expect(within(counts).getByText("Cannot import").nextSibling).toHaveTextContent("1");
    await u.click(screen.getByText("Cannot be imported (1)"));
    expect(screen.getByText("missing or invalid anime id '0'")).toBeVisible();
    await u.click(screen.getByText("Already in your library, with differences (1)"));
    expect(screen.getByRole("cell", { name: "12" })).toBeVisible();
    expect(screen.getByText("Warnings (1)")).toBeInTheDocument();

    // Options.
    await u.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByText(/3 entries are already in your library/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /^Skip/ })).toBeChecked();
    await u.click(screen.getByRole("radio", { name: /Overwrite/ }));
    await u.click(screen.getByRole("checkbox", { name: /Skip entries that cannot be matched/ }));
    await u.click(screen.getByRole("button", { name: "Start import" }));

    // Progress, then the report.
    expect(await screen.findByRole("progressbar", { name: "Import progress" })).toBeInTheDocument();
    // The job is polled once a second, so the final report can take just over the 1 s default.
    expect(await screen.findByText("Import finished", {}, { timeout: 5000 })).toBeInTheDocument();
    const bar = screen.getByRole("progressbar");
    expect(bar).toHaveAttribute("aria-valuenow", "4");
    expect(bar).toHaveAttribute("aria-valuemax", "4");
    const result = screen.getByLabelText("Import result");
    expect(within(result).getByText("Added").nextSibling).toHaveTextContent("2");
    expect(within(result).getByText("Updated").nextSibling).toHaveTextContent("1");
    expect(screen.getByText(/Broken Entry/)).toBeInTheDocument();
    expect(screen.getByText(/not found at the provider/)).toBeInTheDocument();
    expect(screen.getByText("Warnings (1)")).toBeInTheDocument();

    // The commit carried the file and the chosen options as multipart form data.
    const commitRequest = fetchMock.mock.calls
      .map(([input]) => input as Request)
      .find((r) => r.url.endsWith("/api/import/commit"));
    expect(commitRequest?.headers.get("content-type")).toMatch(/multipart\/form-data/);
    const sent = calls.find((c) => c.key === "POST /api/import/commit")?.body as string;
    expect(sent).toContain('name="source"');
    expect(sent).toContain("mal");
    expect(sent).toContain("overwrite");
    expect(sent).toContain("false");
    expect(sent).toContain("<myanimelist/>");

    await u.click(screen.getByRole("button", { name: "Import another list" }));
    expect(screen.getByRole("button", { name: "Preview import" })).toBeDisabled();
  });

  it("imports an AniList username as JSON", async () => {
    const { calls } = mockApi({
      ...auth,
      "POST /api/import/preview": { status: 200, body: { ...report, source: "anilist" } },
      "POST /api/import/commit": { status: 202, body: job("pending", 0) },
      "GET /api/import/jobs/job1": {
        status: 200,
        body: job("done", 4, { report: finalReport }),
      },
    });
    renderApp("/settings/import-export");
    const u = userEvent.setup();
    await screen.findByRole("heading", { name: "Import" });
    await u.click(screen.getByRole("radio", { name: "AniList username" }));
    const preview = screen.getByRole("button", { name: "Preview import" });
    expect(preview).toBeDisabled();
    await u.type(screen.getByRole("textbox", { name: "AniList username" }), "  lum  ");
    await u.click(preview);
    await screen.findByLabelText("Preview summary");
    expect(calls.find((c) => c.key === "POST /api/import/preview")?.body).toEqual({
      source: "anilist",
      username: "lum",
    });
    await u.click(screen.getByRole("button", { name: "Continue" }));
    await u.click(screen.getByRole("radio", { name: /Merge/ }));
    await u.click(screen.getByRole("button", { name: "Start import" }));
    await screen.findByText("Import finished");
    expect(calls.find((c) => c.key === "POST /api/import/commit")?.body).toEqual({
      source: "anilist",
      username: "lum",
      on_conflict: "merge-newer-progress",
      skip_unmatched: true,
    });
  });

  it("offers the right input and file types per source", async () => {
    mockApi(auth);
    renderApp("/settings/import-export");
    const u = userEvent.setup();
    await screen.findByRole("heading", { name: "Import" });
    expect(fileInput().accept).toContain(".xml");
    await u.click(screen.getByRole("radio", { name: /AniList export/ }));
    expect(fileInput().accept).toContain(".json");
    await u.click(screen.getByRole("radio", { name: /LumTracker backup/ }));
    expect(screen.getByText(/downloaded from this page/)).toBeInTheDocument();
  });

  it("imports a Goodreads CSV with its own help text and source", async () => {
    const { calls } = mockApi({
      ...auth,
      "POST /api/import/preview": { status: 200, body: { ...report, source: "goodreads" } },
    });
    renderApp("/settings/import-export");
    const u = userEvent.setup();
    await screen.findByRole("heading", { name: "Import" });
    await u.click(screen.getByRole("radio", { name: /Goodreads library/ }));
    expect(fileInput().accept).toContain(".csv");
    expect(screen.getByText(/choose Export Library/)).toBeInTheDocument();
    await u.click(screen.getByRole("radio", { name: /StoryGraph library/ }));
    expect(screen.getByText(/Request your data export/)).toBeInTheDocument();
    expect(fileInput().accept).toContain(".csv");

    await u.click(screen.getByRole("radio", { name: /Goodreads library/ }));
    await u.upload(fileInput(), new File(["Title\n"], "goodreads_library.csv", { type: "text/csv" }));
    await u.click(screen.getByRole("button", { name: "Preview import" }));
    expect(await screen.findByLabelText("Preview summary")).toBeInTheDocument();
    const sent = calls.find((c) => c.key === "POST /api/import/preview")?.body as string;
    expect(sent).toContain('name="source"');
    expect(sent).toContain("goodreads");
  });

  it("shows a preview error and stays on the first step", async () => {
    mockApi({
      ...auth,
      "POST /api/import/preview": {
        status: 422,
        body: { error: { code: "unprocessable_content", message: "XML with DTDs or entities is not accepted" } },
      },
    });
    renderApp("/settings/import-export");
    await chooseFileAndPreview();
    expect(await screen.findByRole("alert")).toHaveTextContent("XML with DTDs or entities is not accepted");
    expect(screen.getByRole("button", { name: "Preview import" })).toBeInTheDocument();
  });

  it("goes back from the options and the preview", async () => {
    mockApi({ ...auth, "POST /api/import/preview": { status: 200, body: report } });
    renderApp("/settings/import-export");
    const u = await chooseFileAndPreview();
    await screen.findByLabelText("Preview summary");
    await u.click(screen.getByRole("button", { name: "Continue" }));
    await u.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByLabelText("Preview summary")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByRole("button", { name: "Preview import" })).toBeInTheDocument();
  });

  it("shows the games counts of a backup preview", async () => {
    const games = {
      games_to_create: 3,
      games_existing: 1,
      players_to_create: 2,
      players_existing: 1,
      plays_to_create: 5,
      plays_existing: 0,
      plays_invalid: 1,
    };
    mockApi({ ...auth, "POST /api/import/preview": { status: 200, body: { ...report, games } } });
    renderApp("/settings/import-export");
    await chooseFileAndPreview();
    const line = await screen.findByLabelText("Games preview");
    expect(line).toHaveTextContent("3 new games, 2 new players and 5 new plays");
    expect(line).toHaveTextContent("1 plays cannot be restored");
  });

  it("cannot continue when nothing is importable", async () => {
    mockApi({
      ...auth,
      "POST /api/import/preview": {
        status: 200,
        body: { ...report, matched: [], to_fetch: [], conflicts: [], warnings: [], unchanged: 0 },
      },
    });
    renderApp("/settings/import-export");
    await chooseFileAndPreview();
    await screen.findByLabelText("Preview summary");
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
  });

  it("reports a refused commit", async () => {
    mockApi({
      ...auth,
      "POST /api/import/preview": { status: 200, body: report },
      "POST /api/import/commit": {
        status: 409,
        body: { error: { code: "conflict", message: "An import is already running" } },
      },
    });
    renderApp("/settings/import-export");
    const u = await chooseFileAndPreview();
    await screen.findByLabelText("Preview summary");
    await u.click(screen.getByRole("button", { name: "Continue" }));
    await u.click(screen.getByRole("button", { name: "Start import" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("An import is already running");
    expect(screen.getByRole("button", { name: "Start import" })).toBeEnabled();
  });

  it("shows a failed job and its error", async () => {
    mockApi({
      ...auth,
      "POST /api/import/preview": { status: 200, body: report },
      "POST /api/import/commit": { status: 202, body: job("pending", 0) },
      "GET /api/import/jobs/job1": {
        status: 200,
        body: job("failed", 0, { counters: counters(0, { total: 0 }), error: "AniList user 'x' not found" }),
      },
      "GET /api/library": { status: 200, body: { items: [], total: 0, limit: 50, offset: 0 } },
    });
    renderApp("/settings/import-export");
    const u = await chooseFileAndPreview();
    await screen.findByLabelText("Preview summary");
    await u.click(screen.getByRole("button", { name: "Continue" }));
    await u.click(screen.getByRole("button", { name: "Start import" }));
    expect(await screen.findByText("Import failed")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("AniList user 'x' not found");
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "0");
  });

  it("surfaces a job lookup error", async () => {
    mockApi({
      ...auth,
      "POST /api/import/preview": { status: 200, body: report },
      "POST /api/import/commit": { status: 202, body: job("pending", 0) },
      "GET /api/import/jobs/job1": {
        status: 404,
        body: { error: { code: "not_found", message: "Import job not found" } },
      },
    });
    renderApp("/settings/import-export");
    const u = await chooseFileAndPreview();
    await screen.findByLabelText("Preview summary");
    await u.click(screen.getByRole("button", { name: "Continue" }));
    await u.click(screen.getByRole("button", { name: "Start import" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Import job not found");
  });

  it("polls at the configured interval until the job ends", async () => {
    let polls = 0;
    const table: Record<string, Mocked | ((req: Request) => Mocked)> = {
      "GET /api/import/jobs/job1": () => {
        polls += 1;
        return { status: 200, body: job(polls < 3 ? "running" : "done", polls, { report: polls < 3 ? null : finalReport }) };
      },
      "GET /api/library": { status: 200, body: { items: [], total: 0, limit: 50, offset: 0 } },
    };
    mockApi(table);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ProgressStep jobId="job1" pollMs={5} onReset={() => {}} />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Import finished")).toBeInTheDocument();
    expect(polls).toBe(3);
    await act(async () => {
      await new Promise((r) => setTimeout(r, 30));
    });
    expect(polls).toBe(3); // polling stopped
  });
});

describe("BoardGameGeek import", () => {
  const bggPreview = {
    username: "jeroenlam",
    collection_items: 3,
    plays_found: 5,
    truncated: false,
    games_to_create: 3,
    games_existing: 0,
    players_to_create: ["Anna", "bob"],
    players_existing: 0,
    me_matches: ["jeroenlam"],
    unknown_me_names: ["ghost"],
    plays_to_create: 4,
    plays_existing: 0,
    rejected: [{ play_id: 1003, reason: "no valid date" }],
    warnings: ["5 BGG plays are not board games and were skipped"],
  };
  const bggReport = {
    source: "bgg",
    total: 8,
    created: 7,
    updated: 0,
    skipped: 0,
    unmatched: 0,
    failed: 1,
    problems: [],
    warnings: [],
    bgg: {
      username: "jeroenlam",
      games_created: 3,
      games_updated: 0,
      games_skipped: 0,
      players_created: 2,
      plays_created: 4,
      plays_updated: 0,
      plays_skipped: 0,
      plays_failed: 1,
      truncated: false,
    },
  };

  it("previews, maps the me name, and imports", async () => {
    const { calls } = mockApi({
      ...auth,
      "GET /api/import/bgg/status": { status: 200, body: { configured: true, message: null } },
      "POST /api/import/bgg/preview": { status: 200, body: bggPreview },
      "POST /api/import/bgg/commit": { status: 202, body: job("pending", 0) },
      "GET /api/import/jobs/job1": {
        status: 200,
        body: job("done", 8, { counters: counters(8), report: bggReport }),
      },
      "GET /api/library": { status: 200, body: { items: [], total: 0, limit: 50, offset: 0 } },
    });
    renderApp("/settings/import-export");
    const u = userEvent.setup();
    await screen.findByRole("heading", { name: "Import" });
    await u.click(screen.getByRole("radio", { name: /BoardGameGeek/ }));
    await u.type(await screen.findByLabelText("BoardGameGeek username"), " jeroenlam ");
    expect(screen.getByRole("link", { name: /Powered by BoardGameGeek/ })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Preview BoardGameGeek import" }));

    const counts = await screen.findByLabelText("BoardGameGeek preview");
    expect(within(counts).getByText("Plays to add").nextSibling).toHaveTextContent("4");
    expect(screen.getByText(/Anna, bob/)).toBeInTheDocument();
    expect(screen.getByText(/Not found in any play: ghost/)).toBeInTheDocument();
    await u.click(screen.getByText("Plays that cannot be imported (1)"));
    expect(screen.getByText(/no valid date/)).toBeVisible();

    // The "me" names default to the BGG username and can be changed, then previewed again.
    const me = screen.getByLabelText("Your names on BoardGameGeek");
    expect(me).toHaveValue("jeroenlam");
    await u.clear(me);
    await u.type(me, "Jeroen, jeroenlam");
    await u.click(screen.getByRole("button", { name: "Update preview" }));
    await u.click(screen.getByRole("radio", { name: /Merge/ }));
    await u.click(screen.getByRole("button", { name: "Start import" }));

    expect(await screen.findByText("Import finished")).toBeInTheDocument();
    expect(screen.getByText(/3 games and 4 plays added, 2 new players/)).toBeInTheDocument();
    const previews = calls.filter((c) => c.key === "POST /api/import/bgg/preview");
    expect(previews).toHaveLength(2);
    expect(previews[0]?.body).toEqual({
      username: "jeroenlam",
      me_names: [],
      import_collection: true,
      import_plays: true,
      fetch_details: false,
      on_conflict: "skip",
    });
    expect(previews[1]?.body).toMatchObject({ me_names: ["Jeroen", "jeroenlam"] });
    expect(calls.find((c) => c.key === "POST /api/import/bgg/commit")?.body).toMatchObject({
      username: "jeroenlam",
      me_names: ["Jeroen", "jeroenlam"],
      on_conflict: "merge",
    });
  });

  it("says so when the server has no BoardGameGeek token", async () => {
    mockApi({
      ...auth,
      "GET /api/import/bgg/status": {
        status: 200,
        body: { configured: false, message: "BoardGameGeek requires an access token" },
      },
    });
    renderApp("/settings/import-export");
    const u = userEvent.setup();
    await screen.findByRole("heading", { name: "Import" });
    await u.click(screen.getByRole("radio", { name: /BoardGameGeek/ }));
    expect(await screen.findByRole("status")).toHaveTextContent(/no BoardGameGeek token/);
    expect(screen.getByRole("link", { name: /BoardGameGeek setup/ })).toHaveAttribute(
      "href",
      expect.stringContaining("docs/providers/bgg.md"),
    );
    expect(screen.queryByLabelText("BoardGameGeek username")).not.toBeInTheDocument();
  });

  it("shows a BoardGameGeek error from the preview", async () => {
    mockApi({
      ...auth,
      "GET /api/import/bgg/status": { status: 200, body: { configured: true, message: null } },
      "POST /api/import/bgg/preview": {
        status: 404,
        body: { error: { code: "not_found", message: "BoardGameGeek does not know this username" } },
      },
    });
    renderApp("/settings/import-export");
    const u = userEvent.setup();
    await screen.findByRole("heading", { name: "Import" });
    await u.click(screen.getByRole("radio", { name: /BoardGameGeek/ }));
    await u.type(await screen.findByLabelText("BoardGameGeek username"), "nobody");
    await u.click(screen.getByRole("button", { name: "Preview BoardGameGeek import" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("does not know this username");
  });
});
