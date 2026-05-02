/**
 * Typed API client for the RAG backend.
 *
 * Auth is cookie-based — `credentials: "include"` sends the HttpOnly session
 * cookie set by /v1/auth/login. The Vite dev server proxies /v1, /healthz,
 * and /_internal to the API on :8000 so the browser sees both as same-origin
 * (no CORS config required for dev).
 *
 * Namespaces land alongside the UI increments that consume them:
 * UI-1 added `auth`. UI-2 adds `projects`. File / search namespaces follow.
 */

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly body: unknown,
    message?: string,
  ) {
    super(message ?? `HTTP ${status}`);
    this.name = "ApiError";
  }

  /** Best-effort human-readable detail extracted from FastAPI's error body. */
  detail(): string {
    if (this.body && typeof this.body === "object" && "detail" in this.body) {
      const d = (this.body as { detail: unknown }).detail;
      if (typeof d === "string") return d;
      try {
        return JSON.stringify(d);
      } catch {
        /* fall through */
      }
    }
    return this.message;
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(path, {
    credentials: "include",
    ...init,
    headers,
  });

  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(res.status, body);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

// --- Types ---

export type User = {
  id: string;
  email: string;
  name: string | null;
  is_admin: boolean;
  created_at: string;
};

export type LoginInput = { email: string; password: string };
export type RegisterInput = { email: string; password: string; name?: string };

export type ProjectRole = "owner" | "member";

export type Project = {
  id: string;
  name: string;
  description: string | null;
  created_by_user_id: string;
  created_at: string;
  /** The current user's role in this project (set by the API for the requester). */
  your_role: ProjectRole | null;
};

export type ProjectCreateInput = { name: string; description?: string };
export type ProjectUpdateInput = { name?: string; description?: string };

export type AttachmentStatus = "in_progress" | "completed" | "failed";

export type Attachment = {
  id: string;
  store_id: string;
  status: AttachmentStatus;
  attributes: Record<string, unknown>;
  chunking_strategy: Record<string, unknown>;
  pending_chunk_count: number | null;
  error: string | null;
  created_at: string;
  completed_at: string | null;
};

export type ProjectFile = {
  id: string;
  project_id: string;
  filename: string;
  mime_type: string;
  byte_size: number;
  sha256: string;
  created_at: string;
  attachments: Attachment[];
};

export type FileUploadInput = {
  file: File;
  /** Optional override; defaults to {} server-side. */
  chunkingStrategy?: Record<string, unknown>;
  /** Optional StoreFile-level attributes for filter-time scoping. */
  attributes?: Record<string, unknown>;
};

// --- Namespaced surface ---

export const api = {
  auth: {
    me: (): Promise<User> => apiFetch("/v1/auth/me"),
    login: (input: LoginInput): Promise<User> =>
      apiFetch("/v1/auth/login", { method: "POST", body: JSON.stringify(input) }),
    register: (input: RegisterInput): Promise<User> =>
      apiFetch("/v1/auth/register", { method: "POST", body: JSON.stringify(input) }),
    logout: (): Promise<void> => apiFetch("/v1/auth/logout", { method: "POST" }),
  },
  projects: {
    list: (): Promise<Project[]> => apiFetch("/v1/projects"),
    get: (id: string): Promise<Project> => apiFetch(`/v1/projects/${id}`),
    create: (input: ProjectCreateInput): Promise<Project> =>
      apiFetch("/v1/projects", { method: "POST", body: JSON.stringify(input) }),
    update: (id: string, input: ProjectUpdateInput): Promise<Project> =>
      apiFetch(`/v1/projects/${id}`, { method: "PATCH", body: JSON.stringify(input) }),
    delete: (id: string): Promise<void> =>
      apiFetch(`/v1/projects/${id}`, { method: "DELETE" }),
  },
  files: {
    list: (projectId: string): Promise<ProjectFile[]> =>
      apiFetch(`/v1/projects/${projectId}/files`),
    get: (projectId: string, fileId: string): Promise<ProjectFile> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}`),
    upload: (projectId: string, input: FileUploadInput): Promise<ProjectFile> => {
      const fd = new FormData();
      fd.append("file", input.file);
      if (input.chunkingStrategy) {
        fd.append("chunking_strategy", JSON.stringify(input.chunkingStrategy));
      }
      if (input.attributes) {
        fd.append("attributes", JSON.stringify(input.attributes));
      }
      return apiFetch(`/v1/projects/${projectId}/files`, { method: "POST", body: fd });
    },
    delete: (projectId: string, fileId: string): Promise<void> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}`, { method: "DELETE" }),
  },
};
