import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import {
  api,
  type ApiError,
  type EditableText,
  type ProjectChangeContent,
} from "@/lib/api";
import { fileTextKey, filesAllKey } from "@/hooks/useFiles";
import { changesAllKey } from "@/lib/changesKey";

type ChangesScope = { fileId?: string; decisionsOnly?: boolean };

/** A project's changes, newest first, loaded a page at a time. */
export function useChanges(projectId: string | undefined, scope: ChangesScope = {}) {
  const query = useInfiniteQuery({
    queryKey: [
      ...changesAllKey(projectId ?? ""),
      "list",
      scope.fileId ?? null,
      scope.decisionsOnly ?? false,
    ],
    queryFn: ({ pageParam }) =>
      api.changes.list(projectId!, { ...scope, beforeNumber: pageParam }),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next_before_number,
    enabled: !!projectId,
  });
  return { ...query, changes: query.data?.pages.flatMap((page) => page.changes) ?? [] };
}

export function useChangeContent(projectId: string, number: number | undefined) {
  return useQuery<ProjectChangeContent, ApiError>({
    queryKey: [...changesAllKey(projectId), "content", number],
    queryFn: () => api.changes.content(projectId, number!),
    enabled: number !== undefined,
  });
}

export function useRestoreVersion(projectId: string, fileId: string) {
  const qc = useQueryClient();
  return useMutation<
    EditableText,
    ApiError,
    { number: number; expectedSha256: string; reason?: string }
  >({
    mutationFn: ({ number, expectedSha256, reason }) =>
      api.changes.restore(projectId, number, expectedSha256, reason),
    onSuccess: (text) => {
      qc.setQueryData(fileTextKey(projectId, fileId), text);
    },
    // Also after a conflict, so the next attempt compares with the current text.
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
      void qc.invalidateQueries({ queryKey: changesAllKey(projectId) });
    },
  });
}
