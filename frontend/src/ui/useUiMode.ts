import { useContext } from "react";
import { UiModeContext } from "./context";

/**
 * The layout in use (`mode`: "mobile" | "desktop"), the saved choice (`setting`) and what Auto
 * would pick (`detected`). Components pick their layout from `mode` instead of media queries.
 */
export function useUiMode() {
  return useContext(UiModeContext);
}

/** Shorthand for `useUiMode().mode === "mobile"`. */
export function useIsMobile(): boolean {
  return useContext(UiModeContext).mode === "mobile";
}
