import { Navigate, NavLink, Outlet } from "react-router-dom";
import { PageTitle } from "@/components/PageTitle";
import { useAuthStatus } from "@/auth/useAuth";
import { SETTINGS_TABS } from "@/navigation";

const tab = ({ isActive }: { isActive: boolean }) =>
  `-mb-px shrink-0 whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-brand-500 ${
    isActive
      ? "border-brand-500 text-brand-700 dark:text-white"
      : "border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900 dark:text-slate-400 dark:hover:border-slate-600 dark:hover:text-slate-100"
  }`;

/** Settings shell: a route-based tab bar above the active tab's page. */
export function SettingsLayout() {
  const auth = useAuthStatus();
  const isAdmin = !!auth.data?.user?.is_admin;
  const tabs = SETTINGS_TABS.filter((t) => !t.adminOnly || isAdmin);
  return (
    <div className="space-y-6">
      <PageTitle>Settings</PageTitle>
      <nav aria-label="Settings sections" className="overflow-x-auto border-b border-slate-200 dark:border-slate-800">
        <ul className="flex min-w-max">
          {tabs.map((t) => (
            <li key={t.to}>
              <NavLink to={t.to} className={tab}>
                {t.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <Outlet />
    </div>
  );
}

/** Wrap an admin-only tab: non-admins are sent back to General. */
export function AdminOnly({ children }: { children: React.ReactNode }) {
  const auth = useAuthStatus();
  if (auth.isPending) return null;
  if (!auth.data?.user?.is_admin) return <Navigate to="/settings/general" replace />;
  return <>{children}</>;
}
