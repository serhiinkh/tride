import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type ApiError,
  type FileUploadInput,
  type ProjectFile,
} from "@/lib/api";

type FilesScope = { folderId?: string; rootOnly?: boolean };

const filesKey = (projectId: string, scope: FilesScope = {}) =>
  [
    "projects",
    projectId,
    "files",
    scope.folderId ?? null,
    scope.rootOnly ? "root" : null,
  ] as const;

const filesAllKey = (projectId: string) =>
  ["projects", projectId, "files"] as const;

/**
 * Lists files in a project, optionally scoped to a folder. Polls every 2s
 * while any attachment is `in_progress` so ingestion status flips to
 * `completed` without manual refresh; stops once everything is settled.
 */
export function useFiles(projectId: string | undefined, scope: FilesScope = {}) {
  return useQuery<ProjectFile[], ApiError>({
    queryKey: filesKey(projectId ?? "", scope),
    queryFn: () => api.files.list(projectId!, scope),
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
      // Invalidate every files query for this project (any folder scope).
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
    },
  });
}

export function useDeleteFile(projectId: string) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (fileId) => api.files.delete(projectId, fileId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
    },
  });
}
