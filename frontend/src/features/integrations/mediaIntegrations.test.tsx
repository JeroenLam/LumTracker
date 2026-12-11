import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { mockApi } from "@/test/utils";
import { MediaIntegrations } from "./MediaIntegrations";
import { safeUrl, summariseUnits } from "./mediaInfo";

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MediaIntegrations mediaId={5} />
    </QueryClientProvider>,
  );
}

const item = (over: Record<string, unknown> = {}) => ({
  instance_id: 1,
  instance_name: "Living room",
  integration_id: "jellyfin",
  integration_name: "Jellyfin",
  status: "available",
  summary: "All 12 episodes in your library",
  links: [{ label: "Play in Jellyfin", url: "https://jf.example/web/#/details?id=abc" }],
  units: [],
  error: null,
  ...over,
});

describe("safeUrl", () => {
  it("allows web links only", () => {
    expect(safeUrl("https://a.example/x")).toBe("https://a.example/x");
    expect(safeUrl("http://192.168.1.5:8096/web")).toContain("192.168.1.5");
    expect(safeUrl("javascript:alert(1)")).toBeNull();
    expect(safeUrl("data:text/html,<b>")).toBeNull();
    expect(safeUrl("not a url")).toBeNull();
  });
});

describe("summariseUnits", () => {
  it("counts units per state", () => {
    const u = (state: string) => ({ season_number: 1, number: 1, state, detail: null });
    expect(summariseUnits([u("available"), u("available"), u("missing")])).toBe(
      "2 available, 1 missing",
    );
    expect(summariseUnits([])).toBe("");
  });
});

describe("MediaIntegrations", () => {
  it("shows status, summary and safe deep links", async () => {
    mockApi({
      "GET /api/media/5/integrations": {
        status: 200,
        body: [
          item({
            units: [{ season_number: 1, number: 1, state: "available", detail: null }],
            links: [
              { label: "Play in Jellyfin", url: "https://jf.example/play" },
              { label: "Evil", url: "javascript:alert(1)" },
            ],
          }),
        ],
      },
    });
    renderPanel();
    expect(await screen.findByText("Jellyfin · Living room")).toBeInTheDocument();
    expect(screen.getByText("available", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText("All 12 episodes in your library")).toBeInTheDocument();
    expect(screen.getByText("1 available")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Play in Jellyfin" });
    expect(link).toHaveAttribute("href", "https://jf.example/play");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
    expect(screen.queryByRole("link", { name: "Evil" })).not.toBeInTheDocument();
  });

  it("reports an unreachable service without hiding the others", async () => {
    mockApi({
      "GET /api/media/5/integrations": {
        status: 200,
        body: [
          item({ instance_id: 1, status: null, links: [], error: "timed out" }),
          item({ instance_id: 2, instance_name: "Other", integration_name: "Sonarr", status: "monitored" }),
        ],
      },
    });
    renderPanel();
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not reach it: timed out");
    expect(screen.getByText("Sonarr · Other")).toBeInTheDocument();
    expect(screen.getByText("monitored")).toBeInTheDocument();
  });

  it("renders nothing when no service knows the item", async () => {
    const api = mockApi({ "GET /api/media/5/integrations": { status: 200, body: [] } });
    const { container } = renderPanel();
    await vi.waitFor(() => expect(api.calls.length).toBe(1));
    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing when the request fails", async () => {
    const api = mockApi({ "GET /api/media/5/integrations": { status: 500, body: { error: { message: "x" } } } });
    const { container } = renderPanel();
    await vi.waitFor(() => expect(api.calls.length).toBe(1));
    expect(container).toBeEmptyDOMElement();
  });
});
