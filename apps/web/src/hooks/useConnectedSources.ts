import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { filesAllKey } from "@/hooks/useFiles";
import {
  api,
  type ApiError,
  type ConnectedSource,
  type ConnectedSourceBrowser,
  type ConnectorAuthorize,
  type GoogleDriveCreateSourcesInput,
  type GoogleDriveExchangeCode,
  type GoogleDriveExchangeCodeInput,
  type GoogleDriveAuthorizeInput,
  type GoogleDrivePickerConfig,
} from "@/lib/api";

const connectedSourcesKey = (projectId: string) =>
  ["projects", projectId, "connected-sources"] as const;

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
      const attachments = data.files.flatMap((file) => file.attachments);
      if (data.source.status === "syncing" || attachments.some((a) => a.status === "in_progress")) return 2000;
      return attachments.some((a) => a.status === "failed") ? 10000 : false;
    },
  });
}

export function useAuthorizeGoogleDrive(projectId: string) {
  return useMutation<ConnectorAuthorize, ApiError, GoogleDriveAuthorizeInput>({
    mutationFn: (input) => api.connectedSources.authorizeGoogleDrive(projectId, input),
  });
}

export function useGoogleDrivePickerConfig(projectId: string | undefined) {
  return useQuery<GoogleDrivePickerConfig, ApiError>({
    queryKey: [...connectedSourcesKey(projectId ?? ""), "google-drive-picker-config"],
    queryFn: () => api.connectedSources.googleDrivePickerConfig(projectId!),
    enabled: false,
    staleTime: 10 * 60 * 1000,
  });
}

export function useExchangeGoogleDriveCode(projectId: string) {
  return useMutation<
    GoogleDriveExchangeCode,
    ApiError,
    GoogleDriveExchangeCodeInput
  >({
    mutationFn: (input) =>
      api.connectedSources.exchangeGoogleDriveCode(projectId, input),
  });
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
      qc.invalidateQueries({ queryKey: connectedSourcesKey(projectId) });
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
