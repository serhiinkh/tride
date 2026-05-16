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
  return useMutation<OAuthRedirect, ApiError, string>({
    mutationFn: (projectId) => api.oauth.approveConsentRequest(requestId, projectId),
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
  return useMutation<void, ApiError, { clientId: string; projectId: string }>({
    mutationFn: ({ clientId, projectId }) =>
      api.oauth.revokeConnectedApp(clientId, projectId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: CONNECTED_APPS_KEY });
    },
  });
}
