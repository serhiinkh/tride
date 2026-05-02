import { QueryClient } from "@tanstack/react-query";

import { ApiError } from "@/lib/api";

/**
 * Single QueryClient for the app.
 *
 * - `refetchOnWindowFocus: false` because most of our data isn't time-critical
 *   and the constant refetch on tab-focus is more annoying than useful here.
 * - `retry: false` for 4xx — they won't change on a retry. 5xx still retries
 *   the default once.
 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: (failureCount, error) => {
        if (error instanceof ApiError && error.status >= 400 && error.status < 500) {
          return false;
        }
        return failureCount < 1;
      },
    },
    mutations: {
      retry: false,
    },
  },
});
