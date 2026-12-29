import {
  type InfiniteData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useCallback } from "react";

import { filesAllKey } from "@/hooks/useFiles";
import { fileRefreshInterval } from "@/lib/fileProcessing";
import {
  api,
  type ApiError,
  type ConnectedSource,
  type ConnectedSourceBrowser,
  type GoogleDriveCreateSourcesInput,
  type GoogleDriveFolderPage,
  type GoogleDriveFolderQuery,
} from "@/lib/api";

const connectedSourcesKey = (projectId: string) =>
  ["projects", projectId, "connected-sources"] as const;

const DRIVE_FOLDERS_KEY = "google-drive-folders";

const connectedSourceItemsKey = (
  projectId: string,
  sourceId: string,
  parentItemId?: string,
) =>
  [
    "projects",
    projectId,
    "connected-sources",
    sourceId,
    "items",
    parentItemId ?? null,
  ] as const;

export function useConnectedSources(projectId: string | undefined) {
  return useQuery<ConnectedSource[], ApiError>({
    queryKey: connectedSourcesKey(projectId ?? ""),
    queryFn: () => api.connectedSources.list(projectId!),
    enabled: !!projectId,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return false;
      return data.some((source) => source.status === "syncing") ? 2000 : false;
    },
  });
}

export function useConnectedSourceItems(
  projectId: string | undefined,
  sourceId: string | undefined,
  parentItemId: string | undefined,
) {
  return useQuery<ConnectedSourceBrowser, ApiError>({
    queryKey: connectedSourceItemsKey(projectId ?? "", sourceId ?? "", parentItemId),
    queryFn: () => api.connectedSources.items(projectId!, sourceId!, parentItemId),
    enabled: !!projectId && !!sourceId,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return false;
      return data.source.status === "syncing" ? 2000 : fileRefreshInterval(data.files);
    },
  });
}

export function useGoogleDriveFolders(
  projectId: string,
  query: Omit<GoogleDriveFolderQuery, "pageToken">,
  enabled: boolean,
) {
  return useInfiniteQuery<
    GoogleDriveFolderPage,
    ApiError,
    InfiniteData<GoogleDriveFolderPage>,
    readonly unknown[],
    string | null
  >({
    queryKey: [...connectedSourcesKey(projectId), DRIVE_FOLDERS_KEY, query],
    queryFn: ({ pageParam }) =>
      api.connectedSources.googleDriveFolders(projectId, { ...query, pageToken: pageParam }),
    initialPageParam: null,
    getNextPageParam: (last) => last.next_page_token,
    enabled,
    retry: false,
    staleTime: 60 * 1000,
  });
}

/** Drops folders listed with an earlier Google approval. */
export function useForgetGoogleDriveFolders(projectId: string) {
  const qc = useQueryClient();
  return useCallback(
    () => qc.removeQueries({ queryKey: [...connectedSourcesKey(projectId), DRIVE_FOLDERS_KEY] }),
    [qc, projectId],
  );
}

export function useCreateGoogleDriveSources(projectId: string) {
  const qc = useQueryClient();
  return useMutation<ConnectedSource[], ApiError, GoogleDriveCreateSourcesInput>({
    mutationFn: (input) =>
      api.connectedSources.createGoogleDriveSources(projectId, input),
    onSuccess: (createdSources) => {
      qc.setQueryData<ConnectedSource[]>(
        connectedSourcesKey(projectId),
        (existing = []) => {
          const createdIds = new Set(createdSources.map((source) => source.id));
          return [
            ...createdSources,
            ...existing.filter((source) => !createdIds.has(source.id)),
          ];
        },
      );
      qc.invalidateQueries({
        queryKey: connectedSourcesKey(projectId),
        // Connecting ends the temporary Drive access, so folders cannot be
        // listed again until the next Google window.
        predicate: (query) => query.queryKey[3] !== DRIVE_FOLDERS_KEY,
      });
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
    },
  });
}

export function useSyncConnectedSource(projectId: string) {
  const qc = useQueryClient();
  return useMutation<ConnectedSource, ApiError, string>({
    mutationFn: (sourceId) => api.connectedSources.sync(projectId, sourceId),
    onSuccess: (updatedSource) => {
      qc.setQueryData<ConnectedSource[]>(
        connectedSourcesKey(projectId),
        (existing = []) =>
          existing.map((source) =>
            source.id === updatedSource.id ? updatedSource : source,
          ),
      );
      qc.invalidateQueries({ queryKey: connectedSourcesKey(projectId) });
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
    },
  });
}

export function useReconnectConnectedSource(projectId: string) {
  const qc = useQueryClient();
  return useMutation<ConnectedSource, ApiError, string>({
    mutationFn: (sourceId) => api.connectedSources.reconnect(projectId, sourceId),
    onSuccess: (updatedSource) => {
      qc.setQueryData<ConnectedSource[]>(connectedSourcesKey(projectId), (existing = []) =>
        existing.map((source) => (source.id === updatedSource.id ? updatedSource : source)),
      );
      qc.invalidateQueries({ queryKey: connectedSourcesKey(projectId) });
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
    },
  });
}

export function useIgnoreConnectedSourceItem(projectId: string) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, { sourceId: string; itemId: string }>({
    mutationFn: ({ sourceId, itemId }) =>
      api.connectedSources.ignoreItem(projectId, sourceId, itemId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: connectedSourcesKey(projectId) });
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
    },
  });
}

export function useRestoreConnectedSourceItem(projectId: string) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, { sourceId: string; itemId: string }>({
    mutationFn: ({ sourceId, itemId }) =>
      api.connectedSources.restoreItem(projectId, sourceId, itemId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: connectedSourcesKey(projectId) });
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
    },
  });
}

export function useDisconnectConnectedSource(projectId: string) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (sourceId) => api.connectedSources.disconnect(projectId, sourceId),
    onSuccess: (_removed, sourceId) => {
      qc.setQueryData<ConnectedSource[]>(
        connectedSourcesKey(projectId),
        (existing = []) => existing.filter((source) => source.id !== sourceId),
      );
      qc.invalidateQueries({ queryKey: connectedSourcesKey(projectId) });
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
    },
  });
}
