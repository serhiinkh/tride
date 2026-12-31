import { type InfiniteData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  JIRA_TICKETS_PER_PAGE,
  type ApiError,
  type JiraAccount,
  type JiraApp,
  type JiraAppInput,
  type JiraProject,
  type JiraSources,
  type JiraTicket,
  type JiraTicketDetails,
  type JiraTicketText,
} from "@/lib/api";

const appKey = ["admin", "apps", "jira"] as const;
const accountKey = ["jira-account"] as const;
const sourcesKey = (projectId: string) => ["projects", projectId, "jira"] as const;

export function useJiraApp() {
  return useQuery<JiraApp, ApiError>({ queryKey: appKey, queryFn: api.admin.jira });
}

export function useSaveJiraApp() {
  const qc = useQueryClient();
  return useMutation<JiraApp, ApiError, JiraAppInput>({
    mutationFn: api.admin.saveJira,
    onSuccess: (saved) => {
      qc.setQueryData(appKey, saved);
      qc.invalidateQueries({ queryKey: accountKey });
    },
  });
}

/** The Jira account of the signed-in person. */
export function useJiraAccount() {
  return useQuery<JiraAccount, ApiError>({ queryKey: accountKey, queryFn: api.jiraAccount.get });
}

export function useDisconnectJiraAccount() {
  const qc = useQueryClient();
  return useMutation<void, ApiError, void>({
    mutationFn: api.jiraAccount.disconnect,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: accountKey });
      qc.invalidateQueries({ queryKey: appKey });
      // The tickets that this account saw are hidden now.
      qc.invalidateQueries({ queryKey: ["projects"] });
    },
  });
}

/** Jira projects of a project, without those that this person cannot see. */
export function useJiraSources(projectId: string) {
  return useQuery<JiraSources, ApiError>({
    queryKey: sourcesKey(projectId),
    queryFn: () => api.jiraSources.list(projectId),
    enabled: !!projectId,
    refetchInterval: (query) =>
      query.state.data?.sources.some((source) => source.status === "syncing") ? 3000 : false,
  });
}

export function useJiraProjects(projectId: string, enabled: boolean) {
  return useQuery<JiraProject[], ApiError>({
    queryKey: [...sourcesKey(projectId), "choices"],
    queryFn: () => api.jiraSources.projects(projectId),
    enabled,
    retry: false,
    // Another account can see other projects.
    gcTime: 0,
  });
}

export function useJiraTickets(projectId: string, sourceId: string) {
  return useInfiniteQuery<JiraTicket[], ApiError, InfiniteData<JiraTicket[]>, readonly unknown[], number>({
    queryKey: [...sourcesKey(projectId), "tickets", sourceId],
    queryFn: ({ pageParam }) => api.jiraSources.tickets(projectId, sourceId, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last, pages) =>
      last.length === JIRA_TICKETS_PER_PAGE ? pages.length * JIRA_TICKETS_PER_PAGE : null,
  });
}

export function useJiraTicket(projectId: string, ticketId: string) {
  return useQuery<JiraTicketDetails, ApiError>({
    queryKey: [...sourcesKey(projectId), "ticket", ticketId],
    queryFn: () => api.jiraTickets.get(projectId, ticketId),
    refetchInterval: (query) => (query.state.data?.summary_is_coming ? 3000 : false),
  });
}

/** `keys` can hold anything that looks like a key, sorted. */
export function useTicketsByKey(projectId: string, keys: string[]) {
  return useQuery<Record<string, string>, ApiError>({
    queryKey: [...sourcesKey(projectId), "by-key", keys],
    queryFn: () => api.jiraTickets.byKey(projectId, keys),
    enabled: keys.length > 0,
    // The links stay while a new message adds keys.
    placeholderData: (previous, query) => (query?.queryKey[1] === projectId ? previous : undefined),
  });
}

/** Read from Jira each time a ticket is opened. */
export function useJiraTicketText(projectId: string, ticketId: string) {
  const qc = useQueryClient();
  const ticketKey = [...sourcesKey(projectId), "ticket", ticketId];
  return useQuery<JiraTicketText, ApiError>({
    queryKey: [...ticketKey, "text"],
    queryFn: async () => {
      const text = await api.jiraTickets.text(projectId, ticketId);
      // The page was read before Jira said that the text is newer than the summary.
      if (text.summary_is_coming) void qc.invalidateQueries({ queryKey: ticketKey, exact: true });
      return text;
    },
    staleTime: 0,
    retry: false,
  });
}

function useJiraSourceChange<T>(projectId: string, mutationFn: (input: T) => Promise<void>) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, T>({
    mutationFn,
    onSettled: () => {
      qc.invalidateQueries({ queryKey: sourcesKey(projectId) });
      qc.invalidateQueries({ queryKey: accountKey });
    },
  });
}

export function useAddJiraProjects(projectId: string) {
  return useJiraSourceChange(projectId, (chosen: JiraProject[]) => api.jiraSources.add(projectId, chosen));
}

export function useSyncJiraSource(projectId: string) {
  return useJiraSourceChange(projectId, (sourceId: string) => api.jiraSources.sync(projectId, sourceId));
}

export function useRemoveJiraSource(projectId: string) {
  return useJiraSourceChange(projectId, (sourceId: string) => api.jiraSources.remove(projectId, sourceId));
}
