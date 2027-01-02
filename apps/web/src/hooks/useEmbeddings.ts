import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type ApiError, type EmbeddingStatus } from "@/lib/api";

const key = ["admin", "embeddings"] as const;

export function useEmbeddings() {
  return useQuery<EmbeddingStatus, ApiError>({
    queryKey: key,
    queryFn: api.admin.embeddings,
    refetchInterval: ({ state: { data } }) =>
      data?.state === "preparing" || data?.old.some((set) => set.deleting) ? 3_000 : 30_000,
  });
}

function useEmbeddingAction<Input>(action: (input: Input) => Promise<unknown>) {
  const qc = useQueryClient();
  return useMutation<unknown, ApiError, Input>({
    mutationFn: action,
    onSettled: () => qc.invalidateQueries({ queryKey: key }),
  });
}

export const usePrepareEmbeddings = () => useEmbeddingAction<void>(api.admin.prepareEmbeddings);
export const useCancelEmbeddings = () => useEmbeddingAction<void>(api.admin.cancelEmbeddings);
export const useDeleteEmbeddings = () => useEmbeddingAction<number>(api.admin.deleteEmbeddings);
