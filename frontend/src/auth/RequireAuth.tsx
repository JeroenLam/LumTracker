import { Navigate, Outlet, useLocation } from "react-router-dom";
import { Spinner } from "@/components/Spinner";
import { useAuthStatus } from "./useAuth";

/** Route guard: renders children only for signed-in users, otherwise sends them to /login. */
export function RequireAuth() {
  const status = useAuthStatus();
  const location = useLocation();

  if (status.isPending) return <Spinner label="Loading…" />;
  // With data in hand (e.g. restored for offline use) a failed refresh is not fatal.
  if (status.isError && !status.data) {
    return (
      <p role="alert" className="p-8 text-center text-red-600 dark:text-red-400">
        Cannot reach the LumTracker server. Check that it is running, then reload.
      </p>
    );
  }
  if (!status.data.authenticated) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  return <Outlet />;
}
