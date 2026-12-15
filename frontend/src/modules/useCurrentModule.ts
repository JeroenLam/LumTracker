import { useLocation } from "react-router-dom";
import { readLastModule } from "./last";
import { MODULES, getModule, moduleOfPath, type ModuleDef } from "./registry";
import { useModules, type ModuleState } from "./useModules";

/**
 * The module the app is in: the one the URL belongs to (`/read/library` is Read); on a global page
 * (Settings, ...) the one the user was last in, else Watch.
 */
export function useCurrentModule(): ModuleDef {
  const { pathname } = useLocation();
  return moduleOfPath(pathname) ?? getModule(readLastModule() ?? "watch");
}

/** Prefix a module-relative path (`/library`) with the current module's base path. */
export function useModulePath(): (path: string) => string {
  const { basePath } = useCurrentModule();
  return (path) => `${basePath}${path}`;
}

/**
 * Where an entry point with no module in the URL (`/`, an old `/library` link) should land: the
 * last used module if it is still enabled, else the first enabled one.
 */
export function useDefaultModule(): ModuleState {
  const { enabledModules, modules } = useModules();
  const last = readLastModule();
  const pool = enabledModules.length > 0 ? enabledModules : modules;
  return pool.find((m) => m.id === last) ?? pool[0] ?? { ...MODULES[0]!, enabled: true };
}

/** The home of module `target` (`/read/home`): what the module switcher and the hub open. */
export function moduleHome(target: ModuleDef): string {
  return `${target.basePath}/home`;
}

/**
 * The path in module `target` closest to the page at `pathname`: the same top-level screen when
 * the target has it (`/watch/library` -> `/read/library`), else its home.
 */
export function switchTarget(target: ModuleDef, pathname: string): string {
  const current = moduleOfPath(pathname);
  if (current) {
    const screen = `/${pathname.slice(current.basePath.length).split("/")[1] ?? ""}`;
    if (target.navItems.some((i) => i.to === screen)) return `${target.basePath}${screen}`;
  }
  return moduleHome(target);
}
