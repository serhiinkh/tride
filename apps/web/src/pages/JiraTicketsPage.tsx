import { ChevronRight } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link, useParams } from "react-router-dom";

import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useJiraSources, useJiraTickets } from "@/hooks/useJira";
import type { JiraTicket } from "@/lib/api";
import { formatRelative } from "@/lib/utils";

/** The tickets of one Jira project, opened from the Context page like a folder. */
export function JiraTicketsPage() {
  const { projectId = "", sourceId = "" } = useParams<{ projectId: string; sourceId: string }>();
  const jira = useJiraSources(projectId);
  const source = jira.data?.sources.find((item) => item.id === sourceId);
  const tickets = useJiraTickets(projectId, sourceId);
  const { refetch } = tickets;
  const syncedAt = source?.last_sync_at;
  const shownSync = useRef(syncedAt);

  // A sync that ends while the list is open can bring new tickets.
  useEffect(() => {
    if (shownSync.current !== undefined && syncedAt !== shownSync.current) void refetch();
    shownSync.current = syncedAt;
  }, [syncedAt, refetch]);

  const rows = tickets.data?.pages.flat() ?? [];

  return (
    <PageContainer>
      <section className="flex flex-col gap-3">
        <PageHeader
          title="Context"
          description="The files and folders your team and agents work from."
          actions={
            source && (
              <Button asChild variant="outline" size="sm">
                <a href={source.url} target="_blank" rel="noreferrer">Open in Jira</a>
              </Button>
            )
          }
        />
        <nav className="flex min-h-9 items-center gap-1 text-sm" aria-label="Jira breadcrumb">
          <Link
            to={`/projects/${projectId}/files`}
            className="text-muted-foreground hover:text-foreground focus-visible:outline-hidden focus-visible:underline"
          >
            Files
          </Link>
          <ChevronRight className="size-3.5 shrink-0 text-muted-foreground" />
          <span className="truncate" aria-current="page">{source?.name ?? "Jira"}</span>
        </nav>
        {tickets.isPending ? (
          <Card className="h-32 animate-pulse bg-muted/20" />
        ) : tickets.isError ? (
          <Card className="p-6">
            <p role="alert" className="text-sm text-destructive">Failed to load: {tickets.error.detail()}</p>
          </Card>
        ) : rows.length === 0 ? (
          <Card className="p-6">
            <p className="text-sm text-muted-foreground">
              {source?.status === "syncing" ? "Tride is reading the tickets." : "No tickets that you can see."}
            </p>
          </Card>
        ) : (
          <Card className="overflow-hidden p-0">
            {rows.map((ticket) => <TicketRow key={ticket.id} projectId={projectId} ticket={ticket} />)}
          </Card>
        )}
        {tickets.hasNextPage && (
          <Button
            type="button"
            variant="outline"
            className="self-center"
            disabled={tickets.isFetchingNextPage}
            onClick={() => void tickets.fetchNextPage()}
          >
            {tickets.isFetchingNextPage ? "Loading…" : "Show more"}
          </Button>
        )}
      </section>
    </PageContainer>
  );
}

function TicketRow({ projectId, ticket }: { projectId: string; ticket: JiraTicket }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-border px-4 py-3 last:border-b-0">
      <div className="min-w-0">
        <Link
          to={`/projects/${projectId}/files/t/${ticket.id}`}
          className="text-sm font-medium hover:underline [overflow-wrap:anywhere]"
        >
          {ticket.title}
        </Link>
        <p className="mt-0.5 text-xs text-muted-foreground">
          {ticket.summary}
          {ticket.updated_at && ` · Changed ${formatRelative(ticket.updated_at)}`}
        </p>
      </div>
      {ticket.status && <Badge variant="outline" className="shrink-0">{ticket.status}</Badge>}
    </div>
  );
}
