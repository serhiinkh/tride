import { useStore } from "@/lib/store";

export type FileOut = {
  id: string;
  filename: string;
  mime_type: string;
  byte_size: number;
  sha256: string;
  created_at: string;
};

export type VectorStoreOut = {
  id: string;
  name: string;
  description: string | null;
  embedding_dim: number;
  created_at: string;
};

export type VsfStatus = "in_progress" | "completed" | "failed";

export type VectorStoreFileOut = {
  id: string;
  vector_store_id: string;
  file_id: string;
  status: VsfStatus;
  attributes: Record<string, unknown>;
  chunking_strategy: Record<string, unknown>;
  pending_chunk_count: number | null;
  error: string | null;
  created_at: string;
  completed_at: string | null;
};

export type ChunkOut = {
  id: string;
  vector_store_file_id: string;
  vector_store_id: string;
  file_id: string;
  ordinal: number;
  page_no: number | null;
  content: string;
};

export type HitOut = {
  chunk_id: string;
  vector_store_file_id: string;
  vector_store_id: string;
  file_id: string;
  content: string;
  page_no: number | null;
  score: number;
  vector_rank: number | null;
  lexical_rank: number | null;
};

export type SearchResponse = { hits: HitOut[] };

export type QueryResponse = {
  answer: string;
  prompt: { system: string; user: string } | null;
};

export type SearchRequest = {
  vector_store_ids: string[];
  query: string;
  top_k?: number;
  score_threshold?: number;
  filter?: Record<string, unknown> | null;
};

export type QueryRequest = {
  query: string;
  hits: HitOut[];
  include_prompt?: boolean;
};

export type ChunkingStrategy = {
  type?: string;
  max_tokens?: number | null;
  merge_peers?: boolean;
};

export class ApiError extends Error {
  status: number;
  body: unknown;
  constructor(status: number, body: unknown, message: string) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

function authHeaders(): HeadersInit {
  const key = useStore.getState().apiKey;
  return key ? { Authorization: `Bearer ${key}` } : {};
}

async function request<T>(
  path: string,
  init: RequestInit & { json?: unknown } = {},
): Promise<T> {
  const headers: HeadersInit = { ...authHeaders(), ...(init.headers || {}) };
  let body = init.body;
  if (init.json !== undefined) {
    (headers as Record<string, string>)["Content-Type"] = "application/json";
    body = JSON.stringify(init.json);
  }
  const res = await fetch(path, { ...init, headers, body });
  if (!res.ok) {
    let payload: unknown = null;
    try {
      payload = await res.json();
    } catch {
      /* ignore */
    }
    const detail =
      (payload && typeof payload === "object" && "detail" in payload
        ? JSON.stringify((payload as { detail: unknown }).detail)
        : null) ?? res.statusText;
    throw new ApiError(res.status, payload, `${res.status} ${detail}`);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  health: () => request<{ status: string }>("/healthz"),

  // files
  listFiles: () => request<FileOut[]>("/v1/files"),
  uploadFile: async (file: File): Promise<FileOut> => {
    const fd = new FormData();
    fd.append("file", file);
    return request<FileOut>("/v1/files", { method: "POST", body: fd });
  },
  deleteFile: (id: string, force = false) =>
    request<void>(`/v1/files/${id}${force ? "?force=true" : ""}`, {
      method: "DELETE",
    }),
  listChunks: (fileId: string, vectorStoreId?: string, limit = 200) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (vectorStoreId) params.set("vector_store_id", vectorStoreId);
    return request<ChunkOut[]>(`/v1/files/${fileId}/chunks?${params}`);
  },

  // stores
  listStores: () => request<VectorStoreOut[]>("/v1/vector_stores"),
  createStore: (body: { name: string; description?: string }) =>
    request<VectorStoreOut>("/v1/vector_stores", { method: "POST", json: body }),
  deleteStore: (id: string) =>
    request<void>(`/v1/vector_stores/${id}`, { method: "DELETE" }),

  // attachments
  listVsf: (storeId: string, status?: VsfStatus) => {
    const qs = status ? `?status=${status}` : "";
    return request<VectorStoreFileOut[]>(
      `/v1/vector_stores/${storeId}/files${qs}`,
    );
  },
  attachFile: (
    storeId: string,
    body: {
      file_id: string;
      attributes?: Record<string, unknown>;
      chunking_strategy?: ChunkingStrategy;
    },
  ) =>
    request<VectorStoreFileOut>(`/v1/vector_stores/${storeId}/files`, {
      method: "POST",
      json: body,
    }),
  updateVsfAttributes: (
    storeId: string,
    vsfId: string,
    attributes: Record<string, unknown>,
  ) =>
    request<VectorStoreFileOut>(
      `/v1/vector_stores/${storeId}/files/${vsfId}`,
      { method: "PATCH", json: { attributes } },
    ),
  detachFile: (storeId: string, vsfId: string) =>
    request<void>(`/v1/vector_stores/${storeId}/files/${vsfId}`, {
      method: "DELETE",
    }),

  // search / RAG
  search: (body: SearchRequest) =>
    request<SearchResponse>("/v1/search", { method: "POST", json: body }),
  query: (body: QueryRequest) =>
    request<QueryResponse>("/v1/query", { method: "POST", json: body }),
};
