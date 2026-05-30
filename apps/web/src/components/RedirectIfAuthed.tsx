import { Navigate, Outlet, useLocation } from "react-router-dom";

import { AuthLoadingScreen } from "@/components/RequireAuth";
import { useAuth } from "@/hooks/useAuth";

type RedirectState = {
  from?: {
    pathname?: string;
    search?: string;
    hash?: string;
  };
};

/**
 * Inverse of RequireAuth: keeps already-logged-in users out of /login and
 * /register. Used as the layout route for the auth pages.
 */
export function RedirectIfAuthed() {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();
  if (isLoading) return <AuthLoadingScreen />;
  if (isAuthenticated) {
    const from = (location.state as RedirectState | null)?.from;
    const target = from?.pathname ? `${from.pathname}${from.search ?? ""}${from.hash ?? ""}` : "/projects";
    return <Navigate to={target} replace />;
  }
  return <Outlet />;
}
