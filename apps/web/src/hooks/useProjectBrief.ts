import { useQuery } from "@tanstack/react-query";

import { api, type ApiError, type ProjectBrief } from "@/lib/api";

export const projectBriefKey = (projectId: string) =>
  ["projects", projectId, "brief"] as const;

/**
 * Overview and suggested questions for the empty chat. The server regenerates
 * the brief only when the set of ready files changes, so a long stale time is
 * safe. While files are still processing we poll so the brief appears once the
 * first summaries land.
 */
export function useProjectBrief(projectId: string | undefined) {
  return useQuery<ProjectBrief, ApiError>({
    queryKey: projectBriefKey(projectId ?? ""),
    queryFn: () => api.brief.get(projectId!),
    enabled: !!projectId,
    staleTime: 5 * 60 * 1000,
    retry: 1,
    refetchInterval: (query) =>
      query.state.data?.status === "pending" ? 15_000 : false,
  });
}
