import { useState, useSyncExternalStore } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Sheet } from "@/components/Sheet";
import { GlobalSearch } from "@/features/search/GlobalSearch";
import { ModuleSwitcher } from "@/modules/ModuleSwitcher";
import { useCurrentModule } from "@/modules/useCurrentModule";
import { NAV_ITEMS } from "@/navigation";
import { useAuthStatus, useLogout } from "@/auth/useAuth";
import { InstallHint } from "@/pwa/InstallHint";
import { OfflineBanner } from "@/pwa/OfflineBanner";
import { useTheme } from "@/theme/useTheme";
import { isTouchFirst, subscribeDetection } from "@/ui/detect";
import { BackIcon, MoreIcon } from "./icons";
import { ViewSwitch } from "./ViewSwitch";

/** The centred phone-width column used when the mobile layout is forced on a mouse-driven desktop. */
const CAPPED = "mx-auto w-full max-w-[480px]";
const FULL = "mx-auto w-full";

const tab = ({ isActive }: { isActive: boolean }) =>
  `flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 px-1 text-[0.6875rem] font-medium outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand-500 ${
    isActive ? "text-brand-600 dark:text-brand-500" : "text-slate-500 dark:text-slate-400"
  }`;

const isUnder = (pathname: string, to: string) => pathname === to || pathname.startsWith(`${to}/`);

/**
 * Mobile chrome: slim top bar (title, back, theme), bottom tab bar (Home, Library, Search,
 * Calendar, More) and a "More" sheet with the remaining destinations. Content is one column: on
 * any touch-first device it fills the width (even when the browser lays the page out wider, as in
 * "Desktop site" mode or with a small display size); forced on a mouse-driven desktop window it
 * is at most 480px wide and centred.
 */
export function MobileShell() {
  const phone = useSyncExternalStore(subscribeDetection, isTouchFirst, () => false);
  const column = phone ? FULL : CAPPED;
  const edges = phone ? "" : "sm:border-x sm:border-slate-200 sm:dark:border-slate-800";
  const { theme, toggle } = useTheme();
  const status = useAuthStatus();
  const logout = useLogout();
  const location = useLocation();
  const navigate = useNavigate();
  const user = status.data?.user;
  const module = useCurrentModule();
  const items = [...module.navItems.map((i) => ({ ...i, to: `${module.basePath}${i.to}` })), ...NAV_ITEMS].filter(
    (item) => !item.adminOnly || user?.is_admin,
  );
  const tabs = items.filter((i) => i.tab);
  const more = items.filter((i) => !i.tab);
  const current = items.find((i) => isUnder(location.pathname, i.to));
  const topLevel = !!current && (location.pathname === current.to || current.to === "/settings");
  const moreActive = more.some((i) => isUnder(location.pathname, i.to));

  // The sheet is open only for the location it was opened on, so any navigation closes it.
  const [openKey, setOpenKey] = useState<string | null>(null);
  const open = openKey === location.key;
  const close = () => setOpenKey(null);

  return (
    <div className="min-h-dvh">
      <div className={`relative flex min-h-dvh flex-col ${edges} ${column}`}>
        <header className="sticky top-0 z-20 flex min-h-12 items-center gap-1 border-b border-slate-200 bg-white/95 pl-[max(0.5rem,env(safe-area-inset-left))] pr-[max(0.5rem,env(safe-area-inset-right))] pt-[env(safe-area-inset-top)] backdrop-blur dark:border-slate-800 dark:bg-slate-950/95">
          {!topLevel && (
            <button
              type="button"
              onClick={() => void navigate(-1)}
              aria-label="Back"
              className="flex size-11 items-center justify-center rounded-md hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              <BackIcon />
            </button>
          )}
          <p className={`max-w-[32%] min-w-0 shrink truncate text-base font-semibold ${topLevel ? "pl-2" : ""}`}>
            {current?.label ?? "LumTracker"}
          </p>
          <GlobalSearch variant="topbar" />
          <button
            type="button"
            onClick={toggle}
            aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            className="flex size-11 items-center justify-center rounded-md text-lg hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            {theme === "dark" ? "☀️" : "🌙"}
          </button>
        </header>
        <OfflineBanner />
        <InstallHint />
        <main className="flex-1 px-4 pb-[calc(5.5rem+env(safe-area-inset-bottom))] pt-4">
          <Outlet />
          <footer className="mt-8 border-t border-slate-200 pt-3 text-center dark:border-slate-800">
            <ViewSwitch target="desktop" />
          </footer>
        </main>
      </div>

      <nav
        aria-label="Main"
        className={`fixed bottom-0 left-1/2 z-30 flex -translate-x-1/2 border-t border-slate-200 bg-white pb-[env(safe-area-inset-bottom)] dark:border-slate-800 dark:bg-slate-950 ${column}`}
      >
        {tabs.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink key={item.to} to={item.to} end={item.end} className={tab}>
              <Icon width={24} height={24} />
              {item.label}
            </NavLink>
          );
        })}
        <button
          type="button"
          aria-haspopup="dialog"
          aria-expanded={open}
          onClick={() => setOpenKey(open ? null : location.key)}
          className={tab({ isActive: moreActive })}
        >
          <MoreIcon width={24} height={24} />
          More
        </button>
      </nav>

      {open && (
        <Sheet title="More" onClose={close}>
          <ModuleSwitcher variant="sheet" />
          <ul className="-mx-2">
            {more.map((item) => {
              const Icon = item.icon;
              return (
                <li key={item.to}>
                  <NavLink
                    to={item.to}
                    className="flex min-h-12 items-center gap-3 rounded-md px-2 text-base hover:bg-slate-100 dark:hover:bg-slate-800"
                  >
                    <Icon width={22} height={22} />
                    {item.label}
                  </NavLink>
                </li>
              );
            })}
          </ul>
          {user && (
            <div className="mt-4 flex items-center gap-2 border-t border-slate-200 pt-3 text-sm dark:border-slate-800">
              <span className="min-w-0 flex-1 truncate text-slate-500">{user.username}</span>
              {status.data?.mode === "local" && (
                <button
                  type="button"
                  onClick={() => logout.mutate()}
                  className="min-h-11 rounded-md px-3 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Sign out
                </button>
              )}
            </div>
          )}
        </Sheet>
      )}
    </div>
  );
}
