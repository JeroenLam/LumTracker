import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderApp, status, user } from "@/test/utils";

const emptyHome = {
  "GET /api/home": {
    status: 200,
    body: {
      entry_count: 1,
      continue: [],
      new_since: { groups: [], total_units: 0, latest: null },
      upcoming: [],
      planned: [],
    },
  },
};

describe("auth guard", () => {
  it("sends anonymous visitors to the login page", async () => {
    mockApi({ "GET /api/auth/status": status() });
    const { router } = renderApp("/watch/library");
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
  });

  it("shows the app shell to signed-in users", async () => {
    mockApi({ "GET /api/auth/status": status({ authenticated: true, user }) });
    renderApp("/watch/library");
    expect(await screen.findByRole("heading", { name: "Library" })).toBeInTheDocument();
    expect(screen.getByText("admin")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Search" }).length).toBeGreaterThan(0);
  });

  it("redirects / to the home page and unknown paths to a 404 page", async () => {
    mockApi({ "GET /api/auth/status": status({ authenticated: true, user }), ...emptyHome });
    const { router } = renderApp("/");
    await screen.findByRole("heading", { name: "Home" });
    expect(router.state.location.pathname).toBe("/watch/home");
    await router.navigate("/nope");
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });

  it("explains a server that cannot be reached", async () => {
    mockApi({ "GET /api/auth/status": { status: 500, body: { error: { message: "boom" } } } });
    renderApp("/watch/library");
    expect(await screen.findByRole("alert")).toHaveTextContent(/cannot reach/i);
  });
});

describe("login page", () => {
  it("signs in and returns to the page that was asked for", async () => {
    let signedIn = false;
    const api = mockApi({
      "GET /api/auth/status": () =>
        signedIn ? status({ authenticated: true, user }) : status(),
      "POST /api/auth/login": () => {
        signedIn = true;
        return { status: 200, body: user };
      },
    });
    const { router } = renderApp("/watch/search");
    await userEvent.type(await screen.findByLabelText("Username"), "admin");
    await userEvent.type(screen.getByLabelText("Password"), "hunter2hunter2");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Search" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/watch/search");
    expect(api.calls.find((c) => c.key === "POST /api/auth/login")?.body).toEqual({
      username: "admin",
      password: "hunter2hunter2",
    });
  });

  it("shows the server's message for bad credentials", async () => {
    mockApi({
      "GET /api/auth/status": status(),
      "POST /api/auth/login": { status: 401, body: { error: { message: "Invalid username or password" } } },
    });
    renderApp("/login");
    await userEvent.type(await screen.findByLabelText("Username"), "admin");
    await userEvent.type(screen.getByLabelText("Password"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid username or password");
  });

  it("offers first-run account creation, including a setup token", async () => {
    const api = mockApi({
      "GET /api/auth/status": status({ setup_required: true }),
      "POST /api/auth/setup": { status: 201, body: user },
    });
    renderApp("/login");
    expect(await screen.findByRole("heading", { name: "Welcome to LumTracker" })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Username"), "admin");
    await userEvent.type(screen.getByLabelText("Password"), "a long password");
    await userEvent.type(screen.getByLabelText(/Setup token/), "tok");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() =>
      expect(api.calls.find((c) => c.key === "POST /api/auth/setup")?.body).toEqual({
        username: "admin",
        password: "a long password",
        setup_token: "tok",
      }),
    );
  });

  it("does not offer a password form behind a trusting reverse proxy", async () => {
    mockApi({ "GET /api/auth/status": status({ mode: "proxy" }) });
    renderApp("/login");
    expect(await screen.findByText(/handled by your reverse proxy/i)).toBeInTheDocument();
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
  });

  it("skips the form when already signed in", async () => {
    mockApi({ "GET /api/auth/status": status({ authenticated: true, user }), ...emptyHome });
    const { router } = renderApp("/login");
    await screen.findByRole("heading", { name: "Home" });
    expect(router.state.location.pathname).toBe("/watch/home");
  });
});

describe("sign out", () => {
  it("signs out and goes back to the login page", async () => {
    let signedIn = true;
    mockApi({
      "GET /api/auth/status": () => (signedIn ? status({ authenticated: true, user }) : status()),
      "POST /api/auth/logout": () => {
        signedIn = false;
        return { status: 204 };
      },
    });
    renderApp("/watch/library");
    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("hides sign-out in proxy mode", async () => {
    mockApi({ "GET /api/auth/status": status({ mode: "proxy", authenticated: true, user }) });
    renderApp("/watch/library");
    await screen.findByRole("heading", { name: "Library" });
    expect(screen.queryByRole("button", { name: "Sign out" })).not.toBeInTheDocument();
  });
});
