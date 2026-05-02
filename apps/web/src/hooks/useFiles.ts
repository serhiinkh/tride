import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type ApiError,
  type FileUploadInput,
  type ProjectFile,
} from "@/lib/api";

const filesKey = (projectId: string) => ["projects", projectId, "files"] as const;

/**
 * Lists files in a project. Polls every 2s while any attachment is `in_progress`
 * (so the UI shows ingestion status flipping to `completed` without manual refresh)
 * and stops polling once everything is settled.
 */
export function useFiles(projectId: string | undefined) {
  return useQuery<ProjectFile[], ApiError>({
    queryKey: filesKey(projectId ?? ""),
    queryFn: () => api.files.list(projectId!),
    enabled: !!projectId,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return false;
      const hasInFlight = data.some((f) =>
        f.attachments.some((a) => a.status === "in_progress"),
      );
      return hasInFlight ? 2000 : false;
    },
  });
}

export function useUploadFile(projectId: string) {
  const qc = useQueryClient();
  return useMutation<ProjectFile, ApiError, FileUploadInput>({
    mutationFn: (input) => api.files.upload(projectId, input),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: filesKey(projectId) });
    },
  });
}

export function useDeleteFile(projectId: string) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (fileId) => api.files.delete(projectId, fileId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: filesKey(projectId) });
    },
  });
}
