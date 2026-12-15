import { Link, useLocation } from "react-router-dom";
import { switchTarget, useCurrentModule } from "./useCurrentModule";
import { useModules } from "./useModules";

/**
 * Switches between the enabled modules, landing on the same screen in the target when it has one.
 * Hidden modules are not listed, and with a single enabled module there is nothing to switch.
 * `sidebar` is the dark desktop sidebar header; `sheet` is the touch-sized list of the mobile
 * "More" sheet.
 */
export function ModuleSwitcher({ variant }: { variant: "sidebar" | "sheet" }) {
  const { enabledModules } = useModules();
  const current = useCurrentModule();
  const { pathname } = useLocation();
  if (enabledModules.length < 2) return null;

  const sheet = variant === "sheet";
  return (
    <nav
      aria-label="Modules"
      className={sheet ? "mb-3 border-b border-slate-200 pb-3 dark:border-slate-800" : "px-3 pb-2"}
    >
      <ul className={sheet ? "flex gap-2" : "flex gap-1 rounded-lg bg-slate-800 p-1"}>
        {enabledModules.map((m) => {
          const Icon = m.icon;
          const active = m.id === current.id;
          return (
            <li key={m.id} className="min-w-0 flex-1">
              <Link
                to={switchTarget(m, pathname)}
                aria-current={active ? "true" : undefined}
                className={
                  sheet
                    ? `flex min-h-12 flex-col items-center justify-center gap-0.5 rounded-md px-2 text-sm font-medium ${
                        active
                          ? "bg-brand-600 text-white"
                          : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                      }`
                    : `flex flex-col items-center gap-0.5 rounded-md px-1 py-1.5 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-brand-500 ${
                        active ? "bg-brand-600 text-white" : "text-slate-300 hover:bg-slate-700 hover:text-white"
                      }`
                }
              >
                <Icon width={sheet ? 22 : 18} height={sheet ? 22 : 18} />
                <span className="truncate">{m.label}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
