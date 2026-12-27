import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type ApiError, type FileNote } from "@/lib/api";
import { changesAllKey } from "@/lib/changesKey";
import { invalidateFileLists } from "@/lib/filesKey";

export const fileNotesAllKey = (projectId: string) =>
  ["projects", projectId, "file-notes"] as const;

export function useFileNotes(projectId: string, fileId: string) {
  return useQuery<FileNote[], ApiError>({
    queryKey: [...fileNotesAllKey(projectId), fileId],
    queryFn: () => api.fileNotes.list(projectId, fileId),
  });
}

export function useRemoveFileNote(projectId: string, fileId: string) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, { noteId: string; reason?: string }>({
    mutationFn: ({ noteId, reason }) => api.fileNotes.remove(projectId, fileId, noteId, reason),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: fileNotesAllKey(projectId) });
      invalidateFileLists(qc, projectId);
      qc.invalidateQueries({ queryKey: changesAllKey(projectId) });
    },
  });
}
