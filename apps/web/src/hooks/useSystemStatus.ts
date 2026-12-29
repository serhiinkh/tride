import { useQuery } from "@tanstack/react-query";

import { api, type ApiError, type SystemStatus } from "@/lib/api";

export function useSystemStatus() {
  return useQuery<SystemStatus, ApiError>({
    queryKey: ["admin", "system"],
    queryFn: api.admin.system,
    refetchInterval: 15_000,
  });
}
