import { Navigate, Outlet, useLocation } from "react-router-dom";

import { useAuth } from "@/hooks/useAuth";
import { cn } from "@/lib/utils";

/**
 * Route guard for authenticated routes. While the auth state is loading
 * (the initial /me request), renders nothing to avoid a flash of the login
 * page. Once resolved: authed users continue, unauthed users are redirected
 * to /login.
 */
export function RequireAuth() {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) return <AuthLoadingScreen />;
  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }
  return <Outlet />;
}

export function AuthLoadingScreen({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        "flex min-h-screen items-center justify-center bg-background text-foreground",
        className,
      )}
    >
      <div className="space-y-3 text-center">
        <div className="mx-auto size-8 animate-spin rounded-full border-2 border-muted border-t-primary" />
        <div>
          <p className="text-sm font-medium">Checking session</p>
          <p className="mt-1 text-xs text-muted-foreground">
            Cloud startup can take a moment after deploy.
          </p>
        </div>
      </div>
    </div>
  );
}
