import { Navigate, Outlet } from "react-router-dom";

import { useAuth } from "@/hooks/useAuth";

/**
 * Inverse of RequireAuth: keeps already-logged-in users out of /login and
 * /register. Used as the layout route for the auth pages.
 */
export function RedirectIfAuthed() {
  const { isAuthenticated, isLoading } = useAuth();
  if (isLoading) return null;
  if (isAuthenticated) return <Navigate to="/projects" replace />;
  return <Outlet />;
}
