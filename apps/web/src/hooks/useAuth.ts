import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";

import { api, ApiError, type User } from "@/lib/api";
import { forgetSignInAttempt, LEAVE_IAP_URL } from "@/lib/automaticSignIn";

const ME_KEY = ["auth", "me"] as const;

type RedirectState = {
  from?: {
    pathname?: string;
    search?: string;
    hash?: string;
  };
};

/**
 * Returns the current authenticated user, or null if not logged in.
 *
 * The `/v1/auth/me` query runs once on mount and is cached forever (Infinity
 * stale time). Login / register / logout mutations explicitly write to or
 * invalidate this cache, so it stays fresh without polling.
 */
export function useAuth() {
  const { data, isLoading, isError, error } = useQuery<User, ApiError>({
    queryKey: ME_KEY,
    queryFn: api.auth.me,
    staleTime: Infinity,
    retry: false,
  });

  // 401 from /me means "not logged in" — that's a normal app state, not an error.
  const unauthenticated = isError && error instanceof ApiError && error.status === 401;

  return {
    user: data ?? null,
    // Without a database nobody knows who is signed in, so do not send the person to sign in.
    isLoading: isLoading || (!data && isError && error instanceof ApiError && error.unavailable),
    isAuthenticated: !!data && !unauthenticated,
  };
}

/** Cached projects and chats belong to one person, so drop them when someone
 *  signs in or out. */
function startSession(qc: QueryClient, user: User) {
  qc.clear();
  qc.setQueryData(ME_KEY, user);
}

export function useLogin() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  return useMutation<User, ApiError, { email: string; password: string }>({
    mutationFn: api.auth.login,
    onSuccess: (user) => {
      startSession(qc, user);
      const from = (location.state as RedirectState | null)?.from;
      navigate(from?.pathname ? `${from.pathname}${from.search ?? ""}${from.hash ?? ""}` : "/projects", {
        replace: true,
      });
    },
  });
}

export function useRegister() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  return useMutation<
    User,
    ApiError,
    { email: string; password: string; name?: string }
  >({
    mutationFn: api.auth.register,
    onSuccess: (user) => {
      // The register endpoint sets the session cookie itself (bootstrap admin
      // path), so we just need to seed the cache and route.
      startSession(qc, user);
      navigate("/projects", { replace: true });
    },
  });
}

export function useActivate() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  return useMutation<
    User,
    ApiError,
    { token: string; password: string; name?: string }
  >({
    mutationFn: api.auth.activate,
    onSuccess: (user) => {
      startSession(qc, user);
      navigate("/projects", { replace: true });
    },
  });
}

export function useLogout() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const providers = useSignInProviders();
  const behindIap = !!providers.data?.some((provider) => provider.id === "iap");
  return useMutation<void, ApiError, void>({
    mutationFn: api.auth.logout,
    onSuccess: () => {
      if (behindIap) {
        // Without this, one click would sign the same person in again. The page reloads,
        // which also drops everything cached.
        forgetSignInAttempt();
        window.location.replace(LEAVE_IAP_URL);
        return;
      }
      qc.clear();
      navigate("/login?signed_out=1", { replace: true });
    },
  });
}


export function useUpdateProfile() {
  const qc = useQueryClient();
  return useMutation<User, ApiError, {name:string}>({
    mutationFn: api.auth.updateProfile,
    onSuccess: (user) => {
      qc.setQueryData(ME_KEY, user);
      qc.invalidateQueries({queryKey:['projects']});
    },
  });
}

/** Identity providers configured for sign-in (Google, Microsoft). Empty when
 *  only password sign-in is available. */
export function useSignInProviders() {
  return useQuery({
    queryKey: ["auth", "providers"],
    queryFn: api.auth.providers,
    staleTime: Infinity,
    retry: false,
  });
}
