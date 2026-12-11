import { act, renderHook } from "@testing-library/react";
import { useTheme } from "./useTheme";

function prefersDark(dark: boolean) {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (q) => ({ matches: dark, media: q }) as unknown as MediaQueryList,
  );
}

describe("useTheme", () => {
  it("follows the OS preference by default", () => {
    prefersDark(true);
    const { result } = renderHook(() => useTheme());
    expect(result.current.theme).toBe("dark");
    expect(document.documentElement).toHaveClass("dark");
  });

  it("toggles, applies the class and remembers the choice", () => {
    prefersDark(false);
    const { result } = renderHook(() => useTheme());
    expect(result.current.theme).toBe("light");
    act(() => result.current.toggle());
    expect(result.current.theme).toBe("dark");
    expect(document.documentElement).toHaveClass("dark");
    expect(localStorage.getItem("lumtracker.theme")).toBe("dark");
    act(() => result.current.toggle());
    expect(document.documentElement).not.toHaveClass("dark");
  });

  it("a saved choice beats the OS preference", () => {
    prefersDark(true);
    localStorage.setItem("lumtracker.theme", "light");
    const { result } = renderHook(() => useTheme());
    expect(result.current.theme).toBe("light");
  });
});
