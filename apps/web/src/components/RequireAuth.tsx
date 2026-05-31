import { useMemo } from "react";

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
  const hints = [
    "Good things take a second.",
    "Brewing something good…",
    "Waking up the hamsters…",
    "Convincing the bits to cooperate…",
    "Teaching electrons to move faster…",
    "Almost there — pinky promise.",
    "Patience is a virtue. So is fast Wi-Fi.",
    "Summoning your session from the void…",
    "Just a heartbeat away.",
    "Loading awesomeness — please hold.",
  ];
  const hint = useMemo(() => hints[Math.floor(Math.random() * hints.length)], []);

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
            {hint}
          </p>
        </div>
      </div>
    </div>
  );
}
