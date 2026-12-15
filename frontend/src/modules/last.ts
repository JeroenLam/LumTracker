import { MODULES, type ModuleId } from "./registry";

/** localStorage key remembering the module the user was last in (a per-browser UI preference). */
export const LAST_MODULE_KEY = "lumtracker_module";

/** The remembered module, or `null` when none is saved (or storage is unavailable). */
export function readLastModule(): ModuleId | null {
  try {
    const raw = window.localStorage.getItem(LAST_MODULE_KEY);
    return MODULES.find((m) => m.id === raw)?.id ?? null;
  } catch {
    return null;
  }
}

export function writeLastModule(id: ModuleId): void {
  try {
    window.localStorage.setItem(LAST_MODULE_KEY, id);
  } catch {
    /* storage blocked: the module is simply not remembered */
  }
}
