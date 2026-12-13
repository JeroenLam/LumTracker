import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockViewport, mockApi, renderApp, status, user } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };

const rule = (over = {}) => ({
  id: 4,
  name: "Items I am watching",
  media_id: null,
  media_title: null,
  enabled: false,
  notify: true,
  search: true,
  created_at: "2026-01-01T00:00:00Z",
  runs_ok: 2,
  runs_failed: 1,
  last_run_at: "2026-01-02T00:00:00Z",
  last_error: "Sonarr: down",
  ...over,
});

describe("automation page", () => {
  it("lists rules as off with their history under the Automation tab", async () => {
    mockApi({ ...auth, "GET /api/automation/rules": { status: 200, body: [rule()] } });
    renderApp("/settings/automation");
    expect(await screen.findByRole("heading", { name: "Items I am watching" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Automation" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("Off")).toBeInTheDocument();
    expect(screen.getByText(/Every item you are watching/)).toBeInTheDocument();
    expect(screen.getByText(/2 succeeded, 1 failed/)).toBeInTheDocument();
    expect(screen.getByText("Sonarr: down")).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    mockApi({ ...auth, "GET /api/automation/rules": { status: 200, body: [] } });
    renderApp("/settings/automation");
    expect(await screen.findByText("No rules yet.")).toBeInTheDocument();
  });

  it("enables a rule and toggles its actions", async () => {
    let current = rule();
    const api = mockApi({
      ...auth,
      "GET /api/automation/rules": () => ({ status: 200, body: [current] }),
      "PATCH /api/automation/rules/4": () => {
        current = { ...current, enabled: true };
        return { status: 200, body: current };
      },
    });
    renderApp("/settings/automation");
    await userEvent.click(await screen.findByRole("button", { name: "Enable Items I am watching" }));
    await waitFor(() => expect(screen.getByText("On")).toBeInTheDocument());
    expect(api.calls.find((c) => c.key === "PATCH /api/automation/rules/4")?.body).toEqual({ enabled: true });

    await userEvent.click(screen.getByRole("checkbox", { name: "Search" }));
    await waitFor(() =>
      expect(api.calls.filter((c) => c.key === "PATCH /api/automation/rules/4").at(-1)?.body).toEqual({
        search: false,
      }),
    );
  });

  it("creates a rule (always switched off) for one item", async () => {
    let created = false;
    const api = mockApi({
      ...auth,
      "GET /api/automation/rules": () => ({ status: 200, body: created ? [rule({ media_id: 9, media_title: "Severance", name: "Severance" })] : [] }),
      "POST /api/automation/rules": () => {
        created = true;
        return { status: 201, body: rule({ media_id: 9 }) };
      },
    });
    renderApp("/settings/automation");
    await userEvent.click(await screen.findByRole("button", { name: "Add rule" }));
    await userEvent.selectOptions(screen.getByLabelText(/Applies to/), "item");
    await userEvent.type(screen.getByLabelText(/Media id/), "9");
    await userEvent.click(screen.getByRole("button", { name: "Create rule" }));
    expect(await screen.findByText(/Only Severance/)).toBeInTheDocument();
    expect(api.calls.find((c) => c.key === "POST /api/automation/rules")?.body).toEqual({
      media_id: 9,
      notify: true,
      search: true,
      enabled: false,
    });
  });

  it("shows an error when creating fails, and deletes after confirmation", async () => {
    const api = mockApi({
      ...auth,
      "GET /api/automation/rules": { status: 200, body: [rule()] },
      "POST /api/automation/rules": { status: 404, body: { detail: "That item is not in your library" } },
      "DELETE /api/automation/rules/4": { status: 204 },
    });
    renderApp("/settings/automation");
    await userEvent.click(await screen.findByRole("button", { name: "Add rule" }));
    await userEvent.click(screen.getByRole("button", { name: "Create rule" }));
    expect(await screen.findByText(/not in your library/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    await userEvent.click(screen.getByRole("button", { name: "Delete Items I am watching" }));
    expect(api.calls.some((c) => c.key === "DELETE /api/automation/rules/4")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    await waitFor(() => expect(api.calls.some((c) => c.key === "DELETE /api/automation/rules/4")).toBe(true));
  });

  it("opens the rule form as a full-screen sheet in the mobile layout", async () => {
    mockViewport({ narrow: true });
    mockApi({ ...auth, "GET /api/automation/rules": { status: 200, body: [] } });
    renderApp("/settings/automation");
    await userEvent.click(await screen.findByRole("button", { name: "Add rule" }));
    const sheet = screen.getByRole("dialog", { name: "Add rule" });
    expect(sheet.className).toContain("h-dvh");
    expect(within(sheet).getByRole("button", { name: "Create rule" })).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
