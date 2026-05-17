import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type ApiError,
  type CreateFolderInput,
  type Folder,
  type RenameFolderInput,
} from "@/lib/api";

const foldersKey = (projectId: string) =>
  ["projects", projectId, "folders"] as const;
const filesKey = (projectId: string) =>
  ["projects", projectId, "files"] as const;

export function useFolders(projectId: string | undefined) {
  return useQuery<Folder[], ApiError>({
    queryKey: foldersKey(projectId ?? ""),
    queryFn: () => api.folders.list(projectId!),
    enabled: !!projectId,
    staleTime: Infinity,
  });
}

export function useCreateFolder(projectId: string) {
  const qc = useQueryClient();
  return useMutation<Folder, ApiError, CreateFolderInput>({
    mutationFn: (input) => api.folders.create(projectId, input),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: foldersKey(projectId) });
    },
  });
}

export function useRenameFolder(projectId: string) {
  const qc = useQueryClient();
  return useMutation<
    Folder,
    ApiError,
    { folderId: string; input: RenameFolderInput }
  >({
    mutationFn: ({ folderId, input }) =>
      api.folders.rename(projectId, folderId, input),
    onSuccess: () => {
      // Rename rewrites paths on descendant folders + files. Invalidate both.
      qc.invalidateQueries({ queryKey: foldersKey(projectId) });
      qc.invalidateQueries({ queryKey: filesKey(projectId) });
    },
  });
}

export function useDeleteFolder(projectId: string) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (folderId) => api.folders.delete(projectId, folderId),
    onSuccess: () => {
      // Delete cascades to files inside the subtree.
      qc.invalidateQueries({ queryKey: foldersKey(projectId) });
      qc.invalidateQueries({ queryKey: filesKey(projectId) });
    },
  });
}

export function useArchiveFolder(projectId: string) {
  const qc = useQueryClient();
  return useMutation<Folder, ApiError, string>({
    mutationFn: (folderId) => api.folders.archive(projectId, folderId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: foldersKey(projectId) });
      qc.invalidateQueries({ queryKey: filesKey(projectId) });
    },
  });
}

export function useRestoreFolder(projectId: string) {
  const qc = useQueryClient();
  return useMutation<Folder, ApiError, string>({
    mutationFn: (folderId) => api.folders.restore(projectId, folderId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: foldersKey(projectId) });
      qc.invalidateQueries({ queryKey: filesKey(projectId) });
    },
  });
}
