import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type ApiError, type GoogleDriveApp, type GoogleDriveAppInput, type GoogleGroups } from "@/lib/api";

const driveAppKey = ["admin", "apps", "google-drive"] as const;
const clientCheckKey = ["admin", "apps", "google-client-check"] as const;
const DRIVE_STATUS_KEY = "google-drive-status";

export function useGoogleDriveApp() {
  return useQuery<GoogleDriveApp, ApiError>({
    queryKey: driveAppKey,
    queryFn: api.admin.googleDrive,
  });
}

/** Asks Google whether it still accepts the client. */
export function useGoogleClientCheck(enabled: boolean) {
  return useQuery({
    queryKey: clientCheckKey,
    queryFn: api.admin.checkGoogleClient,
    enabled,
    retry: false,
  });
}

export function useSaveGoogleDriveApp() {
  const qc = useQueryClient();
  return useMutation<GoogleDriveApp, ApiError, GoogleDriveAppInput>({
    mutationFn: api.admin.saveGoogleDrive,
    onSuccess: (saved) => {
      qc.setQueryData(driveAppKey, saved);
      qc.resetQueries({ queryKey: clientCheckKey });
      qc.invalidateQueries({ queryKey: [DRIVE_STATUS_KEY] });
    },
  });
}

/** Whether members of a project can connect Google Drive folders. */
export function useGoogleDriveStatus(projectId: string) {
  return useQuery<{ is_on: boolean }, ApiError>({
    queryKey: [DRIVE_STATUS_KEY, projectId],
    queryFn: () => api.connectedSources.googleDriveStatus(projectId),
  });
}

const groupsKey = ["admin", "apps", "google-groups"] as const;

export function useGoogleGroups() {
  return useQuery<GoogleGroups, ApiError>({
    queryKey: groupsKey,
    queryFn: api.admin.googleGroups,
    // The first check runs right after connecting.
    refetchInterval: ({ state }) =>
      state.data?.status === "connected" && !state.data.checked_at ? 3000 : false,
  });
}

export function useDisconnectGoogleGroups() {
  const qc = useQueryClient();
  return useMutation<void, ApiError, void>({
    mutationFn: api.admin.disconnectGoogleGroups,
    onSuccess: () => qc.invalidateQueries({ queryKey: groupsKey }),
  });
}
