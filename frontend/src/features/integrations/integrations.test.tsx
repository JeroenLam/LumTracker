import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user } from "@/test/utils";
import { buildConfig } from "./labels";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

const connector = {
  id: "example",
  name: "Example",
  description: "Reference connector",
  capabilities: { supports_in: true, supports_out: false, supports_webhook: true },
  fields: [
    { name: "base_url", label: "Server URL", description: "Where", type: "string", format: null, required: true, secret: false, default: null, choices: null, minimum: null, maximum: null },
    { name: "api_key", label: "API key", description: null, type: "string", format: null, required: true, secret: true, default: null, choices: null, minimum: null, maximum: null },
    { name: "batch_size", label: "Batch size", description: null, type: "integer", format: null, required: false, secret: false, default: 50, choices: null, minimum: 1, maximum: 500 },
    { name: "verbose", label: "Verbose", description: null, type: "boolean", format: null, required: false, secret: false, default: false, choices: null, minimum: null, maximum: null },
  ],
};

const instance = (over = {}) => ({
  id: 3,
  integration_id: "example",
  integration_name: "Example",
  name: "Home server",
  enabled: true,
  direction: "in",
  conflict_policy: "newest_wins",
  interval_minutes: 60,
  config: { base_url: "http://x", batch_size: 50, verbose: false },
  secrets_set: { api_key: true },
  webhook_enabled: true,
  webhook_path: "/api/integrations/webhook/3",
  webhook_secret: null,
  running: false,
  created_at: "2026-01-01T00:00:00Z",
  last_started_at: "2026-01-02T00:00:00Z",
  last_finished_at: "2026-01-02T00:01:00Z",
  last_status: "partial",
  last_error: "Show X: boom",
  last_summary: "1 created, 0 updated",
  run_count: 2,
  success_count: 1,
  failure_count: 1,
  ...over,
});

const base = {
  ...auth,
  "GET /api/integrations": { status: 200, body: [connector] },
};

describe("integrations page", () => {
  it("is hidden from non-admins", async () => {
    mockApi({
      "GET /api/auth/status": status({ authenticated: true, user: { ...user, is_admin: false } }),
      "GET /api/me/preferences": { status: 200, body: { title_language: "english" } },
      "GET /api/sources": { status: 200, body: [] },
    });
    const { router } = renderApp("/settings/integrations");
    await screen.findByRole("heading", { name: "Settings" });
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings/general"));
    expect(screen.queryByRole("link", { name: "Integrations" })).not.toBeInTheDocument();
  });

  it("shows the tab to admins and lists instances with status", async () => {
    mockApi({ ...base, "GET /api/integrations/instances": { status: 200, body: [instance()] } });
    renderApp("/settings/integrations");
    expect(await screen.findByRole("heading", { name: "Home server" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Integrations" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("partial")).toBeInTheDocument();
    expect(screen.getByText("Show X: boom")).toBeInTheDocument();
    expect(screen.getByText(/Newest change wins/)).toBeInTheDocument();
    expect(screen.getByText("/api/integrations/webhook/3")).toBeInTheDocument();
  });

  it("creates an instance from the generated form and shows the webhook secret once", async () => {
    let created = false;
    const api = mockApi({
      ...base,
      "GET /api/integrations/instances": () => ({ status: 200, body: created ? [instance()] : [] }),
      "POST /api/integrations/instances": () => {
        created = true;
        return { status: 201, body: instance({ webhook_secret: "s3cr3t-token" }) };
      },
    });
    renderApp("/settings/integrations");
    await userEvent.click(await screen.findByRole("button", { name: "Add integration" }));
    const key = screen.getByLabelText("API key");
    expect(key).toHaveAttribute("type", "password");
    expect(screen.getByRole("option", { name: "Import (remote to LumTracker)" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Both ways/ })).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Name"), "Home server");
    await userEvent.type(screen.getByLabelText("Server URL"), "http://x");
    await userEvent.type(key, "abc123");
    await userEvent.click(screen.getByRole("button", { name: "Add integration", description: "" }));
    expect(await screen.findByText(/s3cr3t-token/)).toBeInTheDocument();
    const post = api.calls.find((c) => c.key === "POST /api/integrations/instances");
    expect(post?.body).toMatchObject({
      integration_id: "example",
      name: "Home server",
      direction: "in",
      conflict_policy: "lumtracker_wins",
      interval_minutes: 60,
      config: { base_url: "http://x", api_key: "abc123", batch_size: 50, verbose: false },
    });
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText(/s3cr3t-token/)).not.toBeInTheDocument();
  });

  it("edits with blank secrets left out", async () => {
    const api = mockApi({
      ...base,
      "GET /api/integrations/instances": { status: 200, body: [instance()] },
      "PATCH /api/integrations/instances/3": { status: 200, body: instance({ name: "Renamed" }) },
    });
    renderApp("/settings/integrations");
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const key = screen.getByLabelText("API key");
    expect(key).toHaveValue("");
    expect(key).toHaveAttribute("placeholder", expect.stringMatching(/leave blank/i));
    expect(key).not.toBeRequired();
    const name = screen.getByLabelText("Name");
    await userEvent.clear(name);
    await userEvent.type(name, "Renamed");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.calls.some((c) => c.key === "PATCH /api/integrations/instances/3")).toBe(true));
    const body = api.calls.find((c) => c.key === "PATCH /api/integrations/instances/3")?.body as {
      config: Record<string, unknown>;
    };
    expect(body).toMatchObject({ name: "Renamed" });
    expect(body.config).not.toHaveProperty("api_key");
  });

  it("tests the connection, runs now, toggles and deletes after confirmation", async () => {
    let deleted = false;
    const api = mockApi({
      ...base,
      "GET /api/integrations/instances": () => ({ status: 200, body: deleted ? [] : [instance()] }),
      "POST /api/integrations/instances/3/test": { status: 200, body: { ok: false, message: "authentication failed", details: {} } },
      "POST /api/integrations/instances/3/run": { status: 202, body: instance({ running: true }) },
      "PATCH /api/integrations/instances/3": { status: 200, body: instance({ enabled: false }) },
      "DELETE /api/integrations/instances/3": () => {
        deleted = true;
        return { status: 204 };
      },
    });
    renderApp("/settings/integrations");
    await userEvent.click(await screen.findByRole("button", { name: "Test connection" }));
    expect(await screen.findByText(/Connection failed: authentication failed/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Run now" }));
    await userEvent.click(screen.getByRole("button", { name: "Disable" }));
    await waitFor(() => expect(api.calls.map((c) => c.key)).toContain("PATCH /api/integrations/instances/3"));
    expect(api.calls.find((c) => c.key === "PATCH /api/integrations/instances/3")?.body).toEqual({ enabled: false });
    expect(api.calls.map((c) => c.key)).toContain("POST /api/integrations/instances/3/run");
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(deleted).toBe(false); // needs confirmation
    await userEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    expect(await screen.findByText("No integrations configured yet.")).toBeInTheDocument();
  });

  it("lists the details of a connection test", async () => {
    mockApi({
      ...base,
      "GET /api/integrations/instances": { status: 200, body: [instance()] },
      "POST /api/integrations/instances/3/test": {
        status: 200,
        body: { ok: true, message: "Connected", details: { version: "4.0.9", quality_profiles: "1 = Any, 4 = HD-1080p" } },
      },
    });
    renderApp("/settings/integrations");
    await userEvent.click(await screen.findByRole("button", { name: "Test connection" }));
    expect(await screen.findByText("quality profiles")).toBeInTheDocument();
    expect(screen.getByText("1 = Any, 4 = HD-1080p")).toBeInTheDocument();
    expect(screen.getByText("4.0.9")).toBeInTheDocument();
  });

  it("shows the sync log with item errors", async () => {
    mockApi({
      ...base,
      "GET /api/integrations/instances": { status: 200, body: [instance()] },
      "GET /api/integrations/instances/3/logs": {
        status: 200,
        body: [
          { id: 9, trigger: "manual", direction: "in", started_at: "2026-01-02T00:00:00Z", finished_at: null, status: "partial", created: 1, updated: 0, skipped: 0, conflicts: 0, failed: 1, summary: "1 created, 1 failed", error: null, item_errors: [{ item: "Show X", message: "boom" }] },
        ],
      },
    });
    renderApp("/settings/integrations");
    await userEvent.click(await screen.findByRole("button", { name: "View log" }));
    const list = await screen.findByRole("list", { name: "Sync log of Home server" });
    expect(within(list).getByText("1 created, 1 failed")).toBeInTheDocument();
    expect(within(list).getByText("Show X: boom")).toBeInTheDocument();
  });

  it("shows server errors from the form and the empty states", async () => {
    mockApi({
      ...base,
      "GET /api/integrations/instances": { status: 200, body: [] },
      "POST /api/integrations/instances": { status: 422, body: { error: { message: "api_key: Field required" } } },
    });
    renderApp("/settings/integrations");
    expect(await screen.findByText("No integrations configured yet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add integration" }));
    await userEvent.type(screen.getByLabelText("Name"), "n");
    await userEvent.type(screen.getByLabelText("Server URL"), "http://x");
    await userEvent.type(screen.getByLabelText("API key"), "k");
    await userEvent.click(screen.getAllByRole("button", { name: "Add integration" }).at(-1)!);
    expect(await screen.findByText("api_key: Field required")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("API key")).not.toBeInTheDocument();
  });
});

describe("buildConfig", () => {
  it("converts types and leaves blanks out", () => {
    const fields = connector.fields as never[];
    expect(buildConfig(fields, { base_url: "u", api_key: "", batch_size: "7", verbose: true })).toEqual({
      base_url: "u",
      batch_size: 7,
      verbose: true,
    });
  });
});
