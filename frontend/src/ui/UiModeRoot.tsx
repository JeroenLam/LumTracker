import { Outlet } from "react-router-dom";
import { UiModeProvider } from "./UiModeProvider";

/** Route element that provides the UI mode to every page below it. */
export function UiModeRoot() {
  return (
    <UiModeProvider>
      <Outlet />
    </UiModeProvider>
  );
}
