import { createContext } from "react";
import type { UiMode, UiModeSetting } from "./prefs";

export interface UiModeValue {
  /** What the user chose (Auto / Mobile / Desktop). */
  setting: UiModeSetting;
  /** The layout in use: the setting, or the detected one when the setting is Auto. */
  mode: UiMode;
  /** What Auto would pick right now (narrow viewport or touch-first device). */
  detected: UiMode;
  /** Change the setting locally (state + cookie). Persisting on the server is `useSetUiMode`. */
  setSetting: (setting: UiModeSetting) => void;
}

export const UiModeContext = createContext<UiModeValue>({
  setting: "auto",
  mode: "desktop",
  detected: "desktop",
  setSetting: () => {},
});
