import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ALL_MODULES, mockApi, renderApp, status, user } from "@/test/utils";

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
    // Other cached data (here: the module list, which every page shell keeps mounted) is
    // refetched so titles are not stale.
    await waitFor(() =>
      expect(api.calls.filter((c) => c.key === "GET /api/modules").length).toBeGreaterThan(1),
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

describe("settings > modules", () => {
  const modulesBody = (hidden: string[]) =>
    ALL_MODULES.map((m) => ({ ...m, enabled: !hidden.includes(m.id) }));
  const prefsGet = { "GET /api/me/preferences": { status: 200, body: { title_language: "english", hidden_modules: [] } } };

  it("lists every module and hides one with a PATCH of the full hidden list", async () => {
    let hidden: string[] = ["games"];
    const saved = ["games", "read"]; // what the click is expected to send
    const api = mockApi({
      ...base,
      ...prefsGet,
      "GET /api/modules": () => ({ status: 200, body: modulesBody(hidden) }),
      "PATCH /api/me/preferences": () => {
        hidden = saved;
        return { status: 200, body: { title_language: "english", hidden_modules: hidden } };
      },
    });
    renderApp("/settings/general");
    expect(await screen.findByRole("heading", { name: "Modules" })).toBeInTheDocument();
    const read = await screen.findByRole("checkbox", { name: /Read/ });
    expect(screen.getByRole("checkbox", { name: /Watch/ })).toBeChecked();
    await waitFor(() => expect(screen.getByRole("checkbox", { name: /Games/ })).not.toBeChecked());
    await userEvent.click(read);
    await waitFor(() => expect(api.calls.find((c) => c.key === "PATCH /api/me/preferences")?.body).toEqual({ hidden_modules: ["games", "read"] }));
    await waitFor(() => expect(screen.getByRole("checkbox", { name: /Read/ })).not.toBeChecked());
    // Hidden modules are gone from the switcher (with Games and Read hidden only Watch is left).
    await waitFor(() => expect(screen.queryByRole("navigation", { name: "Modules" })).toBeNull());
  });

  it("shows a module again when it is ticked", async () => {
    let hidden: string[] = ["read", "games"];
    const saved = ["read"];
    const api = mockApi({
      ...base,
      ...prefsGet,
      "GET /api/modules": () => ({ status: 200, body: modulesBody(hidden) }),
      "PATCH /api/me/preferences": () => {
        hidden = saved;
        return { status: 200, body: { title_language: "english", hidden_modules: hidden } };
      },
    });
    renderApp("/settings/general");
    await userEvent.click(await screen.findByRole("checkbox", { name: /Games/ }));
    await waitFor(() => expect(api.calls.find((c) => c.key === "PATCH /api/me/preferences")?.body).toEqual({ hidden_modules: ["read"] }));
  });

  it("keeps the last visible module from being hidden", async () => {
    mockApi({
      ...base,
      ...prefsGet,
      "GET /api/modules": { status: 200, body: modulesBody(["read", "games"]) },
    });
    renderApp("/settings/general");
    await waitFor(() => expect(screen.getByRole("checkbox", { name: /Games/ })).not.toBeChecked());
    expect(screen.getByRole("checkbox", { name: /Watch/ })).toBeDisabled();
    expect(screen.getByText(/at least one module/i)).toBeInTheDocument();
  });
});
