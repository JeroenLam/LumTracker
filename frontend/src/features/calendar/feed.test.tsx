import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { mockApi, renderApp, status, user } from "@/test/utils";

const auth = { "GET /api/auth/status": status({ authenticated: true, user }) };
const calendar = { "GET /api/calendar": { status: 200, body: { start: "2030-01-01", end: "2030-01-07", items: [] } } };
const created = {
  enabled: true,
  created_at: "2030-01-01T00:00:00Z",
  token: "lcal_secret",
  path: "/api/calendar.ics?token=lcal_secret",
};

describe("calendar feed card", () => {
  it("enables the feed, shows the URL once, copies it and disables it", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    const u = userEvent.setup();
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    let enabled = false;
    const { calls } = mockApi({
      ...auth,
      ...calendar,
      "GET /api/calendar/feed": () => ({ status: 200, body: { enabled, created_at: enabled ? created.created_at : null } }),
      "POST /api/calendar/feed": () => {
        enabled = true;
        return { status: 200, body: created };
      },
      "DELETE /api/calendar/feed": () => {
        enabled = false;
        return { status: 204, body: undefined };
      },
    });
    renderApp("/watch/calendar");

    await u.click(await screen.findByRole("button", { name: "Enable calendar feed" }));
    const input = await screen.findByLabelText("Feed URL");
    expect((input as HTMLInputElement).value).toBe("http://localhost:3000/api/calendar.ics?token=lcal_secret");

    await u.click(screen.getByRole("button", { name: "Copy URL" }));
    expect(writeText).toHaveBeenCalledWith((input as HTMLInputElement).value);
    expect(await screen.findByText("Copied.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Generate new link" })).toBeInTheDocument();

    await u.click(screen.getByRole("button", { name: "Disable feed" }));
    await waitFor(() => expect(screen.queryByLabelText("Feed URL")).not.toBeInTheDocument());
    expect(await screen.findByRole("button", { name: "Enable calendar feed" })).toBeInTheDocument();
    expect(calls.map((c) => c.key)).toContain("DELETE /api/calendar/feed");
  });

  it("explains that an existing link cannot be shown again", async () => {
    mockApi({
      ...auth,
      ...calendar,
      "GET /api/calendar/feed": { status: 200, body: { enabled: true, created_at: created.created_at } },
    });
    renderApp("/watch/calendar");
    expect(await screen.findByText(/cannot be shown again/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Feed URL")).not.toBeInTheDocument();
  });
});
