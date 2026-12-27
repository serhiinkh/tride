import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";

import { fileNotesAllKey } from "@/hooks/useFileNotes";
import {
  api,
  type ApiError,
  type ProjectFile,
  type SuggestedUpdate,
  type SuggestedUpdatePreview,
  type SuggestedUpdateStatus,
} from "@/lib/api";
import { changesAllKey } from "@/lib/changesKey";
import { invalidateFileLists } from "@/lib/filesKey";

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
    ...previewQuery(projectId, item?.id ?? ""),
    enabled: item?.status === "open",
  });
}

/** Which open suggestions can no longer be applied. Only those whose file changed since
 *  are checked, because the others cannot be in conflict. */
export function useConflictingIds(
  projectId: string,
  items: SuggestedUpdate[],
  files: Pick<ProjectFile, "id" | "sha256">[],
): Set<string> {
  const hashes = new Map(files.map((file) => [file.id, file.sha256]));
  const changed = items.filter((item) => {
    const hash = hashes.get(item.target_file_id);
    return hash !== undefined && hash !== item.target_file_sha256;
  });
  const previews = useQueries({
    queries: changed.map((item) => previewQuery(projectId, item.id)),
  });
  return new Set(
    changed.filter((_, index) => previews[index]?.data?.state === "conflict").map(({ id }) => id),
  );
}

function previewQuery(projectId: string, suggestedUpdateId: string) {
  return {
    queryKey: [...suggestedUpdatesAllKey(projectId), "preview", suggestedUpdateId],
    queryFn: () => api.suggestedUpdates.preview(projectId, suggestedUpdateId),
  };
}

export function useApplySuggestedUpdate(projectId: string) {
  const qc = useQueryClient();
  return useMutation<
    SuggestedUpdate,
    ApiError,
    { suggestedUpdateId: string; overwriteSha256?: string }
  >({
    mutationFn: ({ suggestedUpdateId, overwriteSha256 }) =>
      api.suggestedUpdates.apply(projectId, suggestedUpdateId, overwriteSha256),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: suggestedUpdatesAllKey(projectId) });
      invalidateFileLists(qc, projectId);
      qc.invalidateQueries({ queryKey: fileNotesAllKey(projectId) });
      qc.invalidateQueries({ queryKey: changesAllKey(projectId) });
    },
    onError: (error) => {
      // The file changed since, so show what it says now.
      if (error.status === 409) {
        qc.invalidateQueries({ queryKey: suggestedUpdatesAllKey(projectId) });
        qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
      }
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
