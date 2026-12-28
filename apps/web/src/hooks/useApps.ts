import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type ApiError, type GoogleDriveApp, type GoogleDriveAppInput } from "@/lib/api";

const driveAppKey = ["admin", "apps", "google-drive"] as const;
const DRIVE_STATUS_KEY = "google-drive-status";

export function useGoogleDriveApp() {
  return useQuery<GoogleDriveApp, ApiError>({
    queryKey: driveAppKey,
    queryFn: api.admin.googleDrive,
  });
}

export function useSaveGoogleDriveApp() {
  const qc = useQueryClient();
  return useMutation<GoogleDriveApp, ApiError, GoogleDriveAppInput>({
    mutationFn: api.admin.saveGoogleDrive,
    onSuccess: (saved) => {
      qc.setQueryData(driveAppKey, saved);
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
