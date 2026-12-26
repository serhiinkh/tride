import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type ApiError,
  type SuggestedUpdate,
  type SuggestedUpdatePreview,
  type SuggestedUpdateStatus,
} from "@/lib/api";
import { changesAllKey } from "@/lib/changesKey";

const suggestedUpdatesKey = (
  projectId: string,
  status?: SuggestedUpdateStatus,
) => ["projects", projectId, "suggested-updates", status ?? "all"] as const;

export const suggestedUpdatesAllKey = (projectId: string) =>
  ["projects", projectId, "suggested-updates"] as const;

const filesAllKey = (projectId: string) => ["projects", projectId, "files"] as const;

export function useSuggestedUpdates(
  projectId: string | undefined,
  status?: SuggestedUpdateStatus,
) {
  return useQuery<SuggestedUpdate[], ApiError>({
    queryKey: suggestedUpdatesKey(projectId ?? "", status),
    queryFn: () => api.suggestedUpdates.list(projectId!, { status }),
    enabled: !!projectId,
    // Agents add suggestions from outside the app, and the menu shows how many wait.
    refetchInterval: status === "open" ? 30_000 : false,
  });
}

export function useSuggestedUpdate(projectId: string, suggestedUpdateId: string) {
  return useQuery<SuggestedUpdate, ApiError>({
    queryKey: [...suggestedUpdatesAllKey(projectId), "one", suggestedUpdateId],
    queryFn: () => api.suggestedUpdates.get(projectId, suggestedUpdateId),
    // Missing means its file was deleted.
    retry: (count, error) => error.status !== 404 && count < 2,
  });
}

/** Reloads after every decision, because applying one suggestion changes the file. */
export function useSuggestedUpdatePreview(projectId: string, item: SuggestedUpdate | undefined) {
  return useQuery<SuggestedUpdatePreview, ApiError>({
    queryKey: [...suggestedUpdatesAllKey(projectId), "preview", item?.id],
    queryFn: () => api.suggestedUpdates.preview(projectId, item!.id),
    enabled: item?.status === "open",
  });
}

export function useApplySuggestedUpdate(projectId: string) {
  const qc = useQueryClient();
  return useMutation<SuggestedUpdate, ApiError, string>({
    mutationFn: (suggestedUpdateId) =>
      api.suggestedUpdates.apply(projectId, suggestedUpdateId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: suggestedUpdatesAllKey(projectId) });
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
      qc.invalidateQueries({ queryKey: changesAllKey(projectId) });
    },
  });
}

export function useSetSuggestedUpdateStatus(projectId: string) {
  const qc = useQueryClient();
  return useMutation<
    SuggestedUpdate,
    ApiError,
    { suggestedUpdateId: string; status: SuggestedUpdateStatus; reason?: string }
  >({
    mutationFn: ({ suggestedUpdateId, status, reason }) =>
      api.suggestedUpdates.updateStatus(projectId, suggestedUpdateId, { status, reason }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: suggestedUpdatesAllKey(projectId) });
      qc.invalidateQueries({ queryKey: changesAllKey(projectId) });
    },
  });
}
