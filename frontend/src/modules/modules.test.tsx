import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { mockApi } from "@/test/utils";
import { MODULES, getModule, moduleOfMediaType, useModules } from "@/modules";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("module registry", () => {
  it("lists watch, read and games with their base paths", () => {
    expect(MODULES.map((m) => [m.id, m.basePath])).toEqual([
      ["watch", "/watch"],
      ["read", "/read"],
      ["games", "/games"],
    ]);
    expect(getModule("games").mediaTypes).toEqual([]);
  });

  it("assigns every media type to exactly one module", () => {
    const all = MODULES.flatMap((m) => m.mediaTypes);
    expect(new Set(all).size).toBe(all.length);
    expect(moduleOfMediaType("anime")?.id).toBe("watch");
    expect(moduleOfMediaType("manga")?.id).toBe("read");
    expect(moduleOfMediaType("podcast")).toBeUndefined();
  });
});

describe("useModules", () => {
  it("merges the server flags and exposes the enabled modules", async () => {
    mockApi({
      "GET /api/modules": {
        status: 200,
        body: [
          { id: "watch", label: "Watch", media_types: ["anime", "movie", "series"], enabled: true },
          { id: "read", label: "Read", media_types: ["manga"], enabled: false },
          { id: "games", label: "Games", media_types: [], enabled: true },
        ],
      },
    });
    const { result } = renderHook(() => useModules(), { wrapper });
    await waitFor(() => expect(result.current.isPending).toBe(false));
    expect(result.current.modules.map((m) => [m.id, m.enabled])).toEqual([
      ["watch", true],
      ["read", false],
      ["games", true],
    ]);
    expect(result.current.enabledModules.map((m) => m.id)).toEqual(["watch", "games"]);
  });

  it("falls back to everything enabled while loading or on error", async () => {
    mockApi({ "GET /api/modules": { status: 500, body: { error: { message: "boom" } } } });
    const { result } = renderHook(() => useModules(), { wrapper });
    expect(result.current.enabledModules).toHaveLength(3);
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.enabledModules).toHaveLength(3);
  });
});
