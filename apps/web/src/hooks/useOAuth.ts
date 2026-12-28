import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type ApiError,
  type OAuthConnectedApp,
  type OAuthConsentRequest,
  type OAuthRedirect,
} from "@/lib/api";

const CONNECTED_APPS_KEY = ["oauth", "connected-apps"] as const;

export function useOAuthConsentRequest(requestId: string | undefined) {
  return useQuery<OAuthConsentRequest, ApiError>({
    queryKey: ["oauth", "request", requestId ?? ""],
    queryFn: () => api.oauth.getConsentRequest(requestId!),
    enabled: !!requestId,
  });
}

export function useApproveOAuthConsent(requestId: string) {
  return useMutation<OAuthRedirect, ApiError, { projectId: string; scopes: string[] }>({
    mutationFn: ({ projectId, scopes }) =>
      api.oauth.approveConsentRequest(requestId, projectId, scopes),
  });
}

export function useDenyOAuthConsent(requestId: string) {
  return useMutation<OAuthRedirect, ApiError, void>({
    mutationFn: () => api.oauth.denyConsentRequest(requestId),
  });
}

export function useConnectedApps() {
  return useQuery<OAuthConnectedApp[], ApiError>({
    queryKey: CONNECTED_APPS_KEY,
    queryFn: api.oauth.connectedApps,
  });
}

export function useRevokeConnectedApp() {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: api.oauth.revokeConnectedApp,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: CONNECTED_APPS_KEY });
    },
  });
}
