import { type InfiniteData, type QueryKey, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api, type ApiError, type ExtractedText, type ProjectFile } from "@/lib/api";
import { filesAllKey } from "@/hooks/useFiles";

type Previewed = Pick<ProjectFile, "id" | "project_id" | "sha256">;

/** An address for the file inside this page. The hash loads a new version by itself. */
export function useFileUrl(file: Previewed, mimeType: string) {
  const query = useQuery<Blob, ApiError>({
    queryKey: [...filesAllKey(file.project_id), file.id, "content", file.sha256],
    queryFn: () => api.files.content(file.project_id, file.id),
    staleTime: Infinity,
    // Files can be large.
    gcTime: 0,
  });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!query.data) return;
    const next = URL.createObjectURL(new Blob([query.data], { type: mimeType }));
    setUrl(next);
    return () => {
      URL.revokeObjectURL(next);
      setUrl(null);
    };
  }, [query.data, mimeType]);
  return { url, isError: query.isError, refetch: query.refetch };
}

/** `version` changes when the file was processed again. */
export function useExtractedText(file: Previewed, version: string) {
  return useInfiniteQuery<ExtractedText, ApiError, InfiniteData<ExtractedText>, QueryKey, number>({
    queryKey: [...filesAllKey(file.project_id), file.id, "extracted-text", version],
    queryFn: ({ pageParam }) =>
      api.files.extractedText(file.project_id, file.id, pageParam),
    initialPageParam: 0,
    getNextPageParam: (page) => page.next_offset,
    staleTime: Infinity,
  });
}
