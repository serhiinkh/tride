import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type ApiError,
  type ProjectToken,
  type ProjectTokenCreateInput,
  type ProjectTokenCreated,
} from "@/lib/api";

const tokensKey = (projectId: string) => ["projects", projectId, "tokens"] as const;

export function useProjectTokens(projectId: string | undefined, enabled = true) {
  return useQuery<ProjectToken[], ApiError>({
    queryKey: tokensKey(projectId ?? ""),
    queryFn: () => api.projectTokens.list(projectId!),
    enabled: !!projectId && enabled,
  });
}

export function useCreateProjectToken(projectId: string) {
  const qc = useQueryClient();
  return useMutation<ProjectTokenCreated, ApiError, ProjectTokenCreateInput>({
    mutationFn: (input) => api.projectTokens.create(projectId, input),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: tokensKey(projectId) });
    },
  });
}

export function useRevokeProjectToken(projectId: string) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (tokenId) => api.projectTokens.revoke(projectId, tokenId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: tokensKey(projectId) });
    },
  });
}
