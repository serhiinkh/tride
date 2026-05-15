import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type ApiError,
  type Project,
  type ProjectCreateInput,
  type ProjectUpdateInput,
} from "@/lib/api";

const LIST_KEY = ["projects"] as const;
const detailKey = (id: string) => ["projects", id] as const;

export function useProjects() {
  return useQuery<Project[], ApiError>({
    queryKey: LIST_KEY,
    queryFn: api.projects.list,
  });
}

export function useProject(id: string | undefined) {
  return useQuery<Project, ApiError>({
    queryKey: detailKey(id ?? ""),
    queryFn: () => api.projects.get(id!),
    enabled: !!id,
  });
}

export function useCreateProject() {
  const qc = useQueryClient();
  return useMutation<Project, ApiError, ProjectCreateInput>({
    mutationFn: api.projects.create,
    onSuccess: (project) => {
      qc.invalidateQueries({ queryKey: LIST_KEY });
      qc.setQueryData(detailKey(project.id), project);
      qc.setQueryData(detailKey(project.slug), project);
    },
  });
}

export function useUpdateProject(id: string) {
  const qc = useQueryClient();
  return useMutation<Project, ApiError, ProjectUpdateInput>({
    mutationFn: (input) => api.projects.update(id, input),
    onSuccess: (project) => {
      qc.invalidateQueries({ queryKey: LIST_KEY });
      qc.setQueryData(detailKey(id), project);
      qc.setQueryData(detailKey(project.id), project);
      qc.setQueryData(detailKey(project.slug), project);
    },
  });
}

export function useDeleteProject() {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (id) => api.projects.delete(id),
    onSuccess: (_, id) => {
      qc.invalidateQueries({ queryKey: LIST_KEY });
      qc.removeQueries({ queryKey: detailKey(id) });
    },
  });
}
