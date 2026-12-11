import { NavLink, Outlet } from "react-router-dom";
import { NAV_ITEMS } from "@/navigation";
import { useAuthStatus, useLogout } from "@/auth/useAuth";
import { useTheme } from "@/theme/useTheme";
import { InstallHint } from "@/pwa/InstallHint";
import { OfflineBanner } from "@/pwa/OfflineBanner";

const link = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-1.5 text-sm font-medium ${
    isActive
      ? "bg-brand-50 text-brand-700 dark:bg-slate-800 dark:text-white"
      : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
  }`;

/** App chrome: header with navigation, theme toggle and sign-out; mobile gets a bottom bar. */
export function Shell() {
  const { theme, toggle } = useTheme();
  const status = useAuthStatus();
  const logout = useLogout();
  const user = status.data?.user;
  const items = NAV_ITEMS.filter((item) => !item.adminOnly || user?.is_admin);

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/90 backdrop-blur dark:border-slate-800 dark:bg-slate-950/90">
        <div className="mx-auto flex max-w-6xl items-center gap-4 px-4 py-2">
          <span className="text-lg font-bold text-brand-600 dark:text-brand-500">LumTracker</span>
          <nav aria-label="Main" className="hidden gap-1 sm:flex">
            {items.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end} className={link}>
                {item.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <button
              type="button"
              onClick={toggle}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              className="rounded-md px-2 py-1.5 text-sm hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              {theme === "dark" ? "☀️" : "🌙"}
            </button>
            {user && (
              <>
                <span className="hidden text-sm text-slate-500 sm:inline">{user.username}</span>
                {status.data?.mode === "local" && (
                  <button
                    type="button"
                    onClick={() => logout.mutate()}
                    className="rounded-md px-3 py-1.5 text-sm hover:bg-slate-100 dark:hover:bg-slate-800"
                  >
                    Sign out
                  </button>
                )}
              </>
            )}
          </div>
        </div>
      </header>
      <OfflineBanner />
      <InstallHint />
      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 pb-24 sm:pb-6">
        <Outlet />
      </main>
      <nav
        aria-label="Main (mobile)"
        className="fixed inset-x-0 bottom-0 z-10 flex justify-around border-t border-slate-200 bg-white p-2 sm:hidden dark:border-slate-800 dark:bg-slate-950"
      >
        {items.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.end} className={link}>
            {item.label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
