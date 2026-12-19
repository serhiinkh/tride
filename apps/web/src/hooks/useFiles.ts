import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type ApiError,
  type EditableText,
  type EditableTextUpdate,
  type FileMetadataUpdate,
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

export const filesAllKey = (projectId: string) =>
  ["projects", projectId, "files"] as const;

const fileTextKey = (projectId: string, fileId: string) =>
  ["projects", projectId, "files", fileId, "text"] as const;

/**
 * Lists files in a project, optionally scoped to a folder. Polls every 2s
 * while any attachment is `in_progress`, or every 10s for failed attachments
 * so a retry from another session becomes visible. Stops when all are ready.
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
      if (hasInFlight) return 2000;
      return data.some((file) => file.attachments.some((a) => a.status === "failed"))
        ? 10000 : false;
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

export function useRetryFile(projectId: string) {
  const qc = useQueryClient();
  return useMutation<ProjectFile, ApiError, string>({
    mutationFn: (fileId) => api.files.retry(projectId, fileId),
    onSuccess: (updated) => {
      qc.setQueriesData<ProjectFile[]>({ queryKey: filesAllKey(projectId) }, (files) =>
        files?.map((file) => file.id === updated.id ? updated : file),
      );
    },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
      void qc.invalidateQueries({ queryKey: ["projects", projectId, "connected-sources"] });
    },
  });
}

export function useFileText(
  projectId: string | undefined,
  fileId: string | undefined,
  enabled: boolean,
) {
  return useQuery<EditableText, ApiError>({
    queryKey: fileTextKey(projectId ?? "", fileId ?? ""),
    queryFn: () => api.files.text(projectId!, fileId!),
    enabled: enabled && !!projectId && !!fileId,
  });
}

export function useUpdateFileText(projectId: string, fileId: string) {
  const qc = useQueryClient();
  return useMutation<ProjectFile, ApiError, EditableTextUpdate>({
    mutationFn: (input) => api.files.updateText(projectId, fileId, input),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
      qc.invalidateQueries({ queryKey: fileTextKey(projectId, fileId) });
    },
  });
}

export function useUpdateFileMetadata(projectId: string) {
  const qc = useQueryClient();
  return useMutation<
    ProjectFile,
    ApiError,
    { fileId: string; input: FileMetadataUpdate }
  >({
    mutationFn: ({ fileId, input }) =>
      api.files.updateMetadata(projectId, fileId, input),
    onSuccess: () => {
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

export function useArchiveFile(projectId: string) {
  const qc = useQueryClient();
  return useMutation<ProjectFile, ApiError, string>({
    mutationFn: (fileId) => api.files.archive(projectId, fileId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
    },
  });
}

export function useRestoreFile(projectId: string) {
  const qc = useQueryClient();
  return useMutation<ProjectFile, ApiError, string>({
    mutationFn: (fileId) => api.files.restore(projectId, fileId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
    },
  });
}
