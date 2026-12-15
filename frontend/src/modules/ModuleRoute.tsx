import { useEffect } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { writeLastModule } from "./last";
import type { ModuleId } from "./registry";
import { switchTarget } from "./useCurrentModule";
import { useModules } from "./useModules";

/**
 * Route element of `/watch`, `/read` and `/games`. Remembers the module as the last used one; a
 * module the user hid redirects to the first enabled module (same screen when it has one).
 */
export function ModuleRoute({ module }: { module: ModuleId }) {
  const { enabledModules, modules, isPending } = useModules();
  const { pathname, search, hash } = useLocation();
  const state = modules.find((m) => m.id === module);
  const first = enabledModules[0];
  const hidden = !isPending && state?.enabled === false && first !== undefined;

  useEffect(() => {
    if (!hidden) writeLastModule(module);
  }, [hidden, module]);

  if (hidden) {
    const to = switchTarget(first, pathname);
    return <Navigate to={`${to}${search}${hash}`} replace />;
  }
  // Keyed so a switch between modules remounts the page (per-module state starts fresh).
  return <Outlet key={module} />;
}
