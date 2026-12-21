import { useQuery } from "@tanstack/react-query";

import { api, type ApiError, type UsageReport } from "@/lib/api";

export function useAdminUsage(project: string, days: number) {
  return useQuery<UsageReport, ApiError>({
    queryKey: ["admin", "usage", project, days],
    queryFn: () => api.admin.usage(days, project),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useUsageProjects() {
  return useQuery<Array<{ id: string; name: string }>, ApiError>({
    queryKey: ["admin", "usage-projects"],
    queryFn: api.admin.usageProjects,
    staleTime: 30_000,
    retry: 1,
  });
}
