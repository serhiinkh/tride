import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type AddMemberInput, type ApiError, type Member } from "@/lib/api";

const membersKey = (projectId: string) =>
  ["projects", projectId, "members"] as const;

export function useMembers(projectId: string | undefined) {
  return useQuery<Member[], ApiError>({
    queryKey: membersKey(projectId ?? ""),
    queryFn: () => api.members.list(projectId!),
    enabled: !!projectId,
  });
}

export function useAddMember(projectId: string) {
  const qc = useQueryClient();
  return useMutation<Member, ApiError, AddMemberInput>({
    mutationFn: (input) => api.members.add(projectId, input),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: membersKey(projectId) });
    },
  });
}

export function useRemoveMember(projectId: string) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (userId) => api.members.remove(projectId, userId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: membersKey(projectId) });
    },
  });
}

export function useResendInvite(projectId: string) {
  return useMutation<{ activation_url: string }, ApiError, string>({
    mutationFn: (userId) => api.members.resendInvite(projectId, userId),
  });
}
