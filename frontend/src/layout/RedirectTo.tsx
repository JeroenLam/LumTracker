import { Navigate, useLocation } from "react-router-dom";

/** Redirect for a moved URL that keeps the query string and hash. */
export function RedirectTo({ to }: { to: string }) {
  const { search, hash } = useLocation();
  return <Navigate to={`${to}${search}${hash}`} replace />;
}
