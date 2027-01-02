import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type ApiError, type RoleChoice } from "@/lib/api";

const key = ["admin", "model-choices"] as const;

export function useModelChoices() {
  return useQuery<RoleChoice[], ApiError>({ queryKey: key, queryFn: api.admin.modelChoices });
}

export function useSaveModelChoice() {
  const qc = useQueryClient();
  return useMutation<RoleChoice[], ApiError, { role: RoleChoice["role"]; model: string | null }>({
    mutationFn: api.admin.saveModelChoice,
    onSuccess: (choices) => qc.setQueryData(key, choices),
    // The test request of the new model is in the status and the usage too.
    onSettled: () => qc.invalidateQueries({ queryKey: ["admin"] }),
  });
}
