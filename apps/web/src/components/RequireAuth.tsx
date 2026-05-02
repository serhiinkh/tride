import { Navigate, Outlet, useLocation } from "react-router-dom";

import { useAuth } from "@/hooks/useAuth";

/**
 * Route guard for authenticated routes. While the auth state is loading
 * (the initial /me request), renders nothing to avoid a flash of the login
 * page. Once resolved: authed users continue, unauthed users are redirected
 * to /login.
 */
export function RequireAuth() {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) return null;
  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }
  return <Outlet />;
}
