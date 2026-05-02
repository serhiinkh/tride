import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { api, ApiError, type User } from "@/lib/api";

const ME_KEY = ["auth", "me"] as const;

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
    isLoading,
    isAuthenticated: !!data && !unauthenticated,
  };
}

export function useLogin() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  return useMutation<User, ApiError, { email: string; password: string }>({
    mutationFn: api.auth.login,
    onSuccess: (user) => {
      qc.setQueryData(ME_KEY, user);
      navigate("/projects", { replace: true });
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
    mutationFn: async (input) => {
      // Register doesn't return a session cookie — log in immediately so the
      // user lands authenticated.
      await api.auth.register(input);
      return api.auth.login({ email: input.email, password: input.password });
    },
    onSuccess: (user) => {
      qc.setQueryData(ME_KEY, user);
      navigate("/projects", { replace: true });
    },
  });
}

export function useLogout() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  return useMutation<void, ApiError, void>({
    mutationFn: api.auth.logout,
    onSuccess: () => {
      qc.setQueryData(ME_KEY, null);
      qc.removeQueries({ queryKey: ME_KEY });
      navigate("/login", { replace: true });
    },
  });
}
