import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { GlobalSearch } from "@/features/search/GlobalSearch";
import { ModuleSwitcher } from "@/modules/ModuleSwitcher";
import { useCurrentModule } from "@/modules/useCurrentModule";
import { NAV_ITEMS, type NavItem } from "@/navigation";
import { useAuthStatus, useLogout } from "@/auth/useAuth";
import { useTheme } from "@/theme/useTheme";
import { InstallHint } from "@/pwa/InstallHint";
import { OfflineBanner } from "@/pwa/OfflineBanner";
import { ViewSwitch } from "./ViewSwitch";
import { useUiMode } from "@/ui/useUiMode";
import { CloseIcon, LogoIcon, MenuIcon } from "./icons";

const SIDEBAR_ID = "app-sidebar";

const link = ({ isActive }: { isActive: boolean }) =>
  `group flex items-center gap-3 border-l-4 px-4 py-2.5 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand-500 ${
    isActive
      ? "border-brand-500 bg-slate-800 text-white"
      : "border-transparent text-slate-300 hover:bg-slate-800/60 hover:text-white"
  }`;

function NavEntry({ item }: { item: NavItem }) {
  const Icon = item.icon;
  return (
    <li>
      <NavLink to={item.to} end={item.end} className={link}>
        <Icon className="shrink-0" />
        {item.label}
      </NavLink>
    </li>
  );
}

/** Desktop chrome: dark sidebar (slide-over below md), slim header with user menu, content outlet. */
export function DesktopShell() {
  const { theme, toggle } = useTheme();
  const status = useAuthStatus();
  const logout = useLogout();
  const location = useLocation();
  const { detected } = useUiMode();
  const user = status.data?.user;
  const module = useCurrentModule();
  // The module's own entries live under its base path; the global ones (Settings) do not.
  const items = [...module.navItems.map((i) => ({ ...i, to: `${module.basePath}${i.to}` })), ...NAV_ITEMS].filter(
    (item) => !item.adminOnly || user?.is_admin,
  );
  const primary = items.filter((i) => i.group === "primary");
  const bottom = items.filter((i) => i.group === "bottom");
  const current = items.find((i) => location.pathname === i.to || location.pathname.startsWith(`${i.to}/`));

  // The menu is open only for the location it was opened on, so any navigation closes it.
  const [openKey, setOpenKey] = useState<string | null>(null);
  const open = openKey === location.key;
  const menuButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpenKey(null);
        menuButton.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <div className="min-h-dvh">
      {open && (
        <div
          data-testid="sidebar-overlay"
          aria-hidden="true"
          onClick={() => setOpenKey(null)}
          className="fixed inset-0 z-30 bg-black/50 md:hidden"
        />
      )}
      <aside
        id={SIDEBAR_ID}
        className={`fixed inset-y-0 left-0 z-40 flex w-55 flex-col bg-slate-900 text-slate-300 transition-transform duration-200 md:visible md:translate-x-0 dark:border-r dark:border-slate-800 ${
          open ? "translate-x-0" : "invisible -translate-x-full"
        }`}
      >
        <div className="flex h-12 items-center gap-2 px-4 text-white">
          <Link to={`${module.basePath}/home`} className="flex items-center gap-2 text-lg font-bold">
            <LogoIcon className="text-brand-500" width={24} height={24} />
            LumTracker
          </Link>
          <button
            type="button"
            onClick={() => {
              setOpenKey(null);
              menuButton.current?.focus();
            }}
            aria-label="Close menu"
            className="ml-auto rounded-md p-1 hover:bg-slate-800 md:hidden"
          >
            <CloseIcon />
          </button>
        </div>
        <ModuleSwitcher variant="sidebar" />
        <nav aria-label="Main" className="flex min-h-0 flex-1 flex-col">
          <ul className="flex-1 overflow-y-auto py-2">
            {primary.map((item) => (
              <NavEntry key={item.to} item={item} />
            ))}
          </ul>
          <ul className="border-t border-slate-800 py-2">
            {bottom.map((item) => (
              <NavEntry key={item.to} item={item} />
            ))}
          </ul>
        </nav>
      </aside>

      <div className="flex min-h-dvh flex-col md:pl-55">
        <header className="sticky top-0 z-20 flex h-12 items-center gap-2 border-b border-slate-200 bg-white/90 px-4 backdrop-blur dark:border-slate-800 dark:bg-slate-950/90">
          <button
            ref={menuButton}
            type="button"
            onClick={() => setOpenKey(open ? null : location.key)}
            aria-label="Menu"
            aria-expanded={open}
            aria-controls={SIDEBAR_ID}
            className="-ml-2 rounded-md p-2 hover:bg-slate-100 md:hidden dark:hover:bg-slate-800"
          >
            <MenuIcon />
          </button>
          <p className="hidden max-w-40 truncate text-sm font-semibold text-slate-700 sm:block dark:text-slate-200">{current?.label ?? ""}</p>
          <div className="ml-auto flex min-w-0 items-center gap-2">
            <GlobalSearch variant="header" />
            <button
              type="button"
              onClick={toggle}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              className="shrink-0 rounded-md px-2 py-1.5 text-sm hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              {theme === "dark" ? "☀️" : "🌙"}
            </button>
            {user && (
              <>
                <span className="hidden max-w-32 truncate text-sm text-slate-500 sm:inline">{user.username}</span>
                {status.data?.mode === "local" && (
                  <button
                    type="button"
                    onClick={() => logout.mutate()}
                    className="shrink-0 rounded-md px-3 py-1.5 text-sm whitespace-nowrap hover:bg-slate-100 dark:hover:bg-slate-800"
                  >
                    Sign out
                  </button>
                )}
              </>
            )}
          </div>
        </header>
        <OfflineBanner />
        <InstallHint />
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6">
          <Outlet />
          {detected === "mobile" && (
            <footer className="mt-8 border-t border-slate-200 pt-4 text-center dark:border-slate-800">
              <ViewSwitch target="mobile" />
            </footer>
          )}
        </main>
      </div>
    </div>
  );
}
