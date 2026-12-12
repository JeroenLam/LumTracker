import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user } from "@/test/utils";

const base = {
  "GET /api/auth/status": status({ authenticated: true, user }),
  "GET /api/sources": { status: 200, body: [] },
};

const select = () => screen.findByRole("combobox", { name: "Title language" });

describe("settings > display", () => {
  it("shows the saved title language with every option and the fallback hint", async () => {
    mockApi({
      ...base,
      "GET /api/me/preferences": { status: 200, body: { title_language: "romaji" } },
    });
    renderApp("/settings/general");
    expect(await screen.findByRole("heading", { name: "Display" })).toBeInTheDocument();
    const box = await select();
    expect(box).toHaveValue("romaji");
    expect(
      within(box).getAllByRole("option").map((o) => o.textContent),
    ).toEqual(["English", "Romaji", "Native", "Provider default"]);
    expect(box).toHaveAccessibleDescription(/falls back to the romaji title/i);
  });

  it("saves at once with PATCH and refreshes every cached query", async () => {
    let language = "english";
    const api = mockApi({
      ...base,
      "GET /api/me/preferences": () => ({ status: 200, body: { title_language: language } }),
      "PATCH /api/me/preferences": () => {
        language = "native";
        return { status: 200, body: { title_language: "native" } };
      },
    });
    renderApp("/settings/general");
    await userEvent.selectOptions(await select(), "native");
    expect(await screen.findByRole("combobox", { name: "Title language" })).toHaveValue("native");
    expect(api.calls.find((c) => c.key === "PATCH /api/me/preferences")?.body).toEqual({
      title_language: "native",
    });
    // Other cached data (here: the sources list) is refetched so titles are not stale.
    await waitFor(() =>
      expect(api.calls.filter((c) => c.key === "GET /api/sources").length).toBeGreaterThan(1),
    );
  });

  it("rolls back and shows the error when saving fails", async () => {
    mockApi({
      ...base,
      "GET /api/me/preferences": { status: 200, body: { title_language: "english" } },
      "PATCH /api/me/preferences": {
        status: 500,
        body: { error: { code: "x", message: "database is locked" } },
      },
    });
    renderApp("/settings/general");
    await userEvent.selectOptions(await select(), "default");
    expect(await screen.findByText(/database is locked/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Title language" })).toHaveValue("english"));
  });

  it("shows the error when the preference cannot be loaded", async () => {
    mockApi({
      ...base,
      "GET /api/me/preferences": {
        status: 500,
        body: { error: { code: "x", message: "preferences unavailable" } },
      },
    });
    renderApp("/settings/general");
    expect(await screen.findByText("preferences unavailable")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Title language" })).not.toBeInTheDocument();
  });
});
