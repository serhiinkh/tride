import { ArrowLeft } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";

import { AssistantMarkdown } from "@/components/chat/AssistantMarkdown";
import { DocumentText } from "@/components/DocumentText";
import { PageContainer } from "@/components/PageContainer";
import { TicketLinks } from "@/components/TicketLinks";
import { TextLoader } from "@/components/TextLoader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import { useJiraTicket, useJiraTicketText } from "@/hooks/useJira";
import type { JiraConnection, JiraTicket, JiraTicketDetails } from "@/lib/api";
import { formatRelative } from "@/lib/utils";

/** What this ticket says about the other one, and the other way round. */
const CONNECTIONS: Record<string, [string, string]> = {
  part_of: ["Part of", "Contains"],
  blocks: ["Blocks", "Blocked by"],
  caused_by: ["Caused by", "Causes"],
  mentions: ["Mentions", "Mentioned in"],
};

/** One Jira ticket, opened from the Context page like a document. */
export function JiraTicketPage() {
  const { projectId = "", ticketId = "" } = useParams<{ projectId: string; ticketId: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const details = useJiraTicket(projectId, ticketId);
  const text = useJiraTicketText(projectId, ticketId);

  const texts = useMemo(
    () => [
      details.data?.summary ?? "",
      text.data?.description ?? details.data?.description ?? "",
      ...(text.data?.comments ?? []).map((comment) => comment.text),
    ],
    [details.data, text.data],
  );

  if (details.isPending) {
    return (
      <PageContainer>
        <Card className="p-6">
          <TextLoader label="Loading the ticket" lines={5} />
        </Card>
      </PageContainer>
    );
  }
  if (!details.data) {
    const isMissing = details.error?.status === 404;
    return (
      <PageContainer>
        <Empty className="border py-12">
          <EmptyHeader>
            <EmptyTitle>{isMissing ? "Ticket not found" : "Could not load this ticket"}</EmptyTitle>
            <EmptyDescription>
              {isMissing
                ? "It may have been deleted, or your Jira account cannot open it."
                : "Check your connection and try again."}
            </EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            {isMissing ? (
              <Button asChild variant="outline">
                <Link to={`/projects/${projectId}/files`}>Go to Context</Link>
              </Button>
            ) : (
              <Button variant="outline" onClick={() => void details.refetch()}>Try again</Button>
            )}
          </EmptyContent>
        </Empty>
      </PageContainer>
    );
  }

  const { source_id: sourceId } = details.data;
  // What was saved shows at once, and what Jira says now takes its place.
  const ticket = text.data?.ticket ?? details.data.ticket;
  const back = () => {
    // "default" means this page was opened directly, so there is nothing behind it.
    if (location.key !== "default") void navigate(-1);
    else void navigate(`/projects/${projectId}/files/j/${sourceId}`);
  };

  return (
    <PageContainer>
      <section className="flex flex-col gap-3">
        <div className="flex min-h-9 flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2">
            <Button
              variant="ghost"
              size="icon"
              className="size-8 shrink-0 text-muted-foreground"
              aria-label="Back"
              title="Back"
              onClick={back}
            >
              <ArrowLeft className="size-4" />
            </Button>
            <h1 className="min-w-0 text-lg font-semibold tracking-tight [overflow-wrap:anywhere]">{ticket.title}</h1>
          </div>
          {ticket.url && (
            <Button asChild variant="outline" size="sm" className="h-8">
              <a href={ticket.url} target="_blank" rel="noreferrer">Open in Jira</a>
            </Button>
          )}
        </div>
        <TicketLinks projectId={projectId} texts={texts} exceptId={ticketId}>
          <div className="grid items-start gap-3 lg:grid-cols-[minmax(0,1fr)_20rem]">
            <aside className="flex min-w-0 flex-col gap-3 lg:order-last">
              <TicketAbout
                key={ticket.id}
                details={details.data}
                ticket={ticket}
                labels={text.data?.labels ?? details.data.labels}
              />
              <TicketConnections projectId={projectId} connections={details.data.connections} />
            </aside>
            <TicketText saved={details.data.description} text={text} />
          </div>
        </TicketLinks>
      </section>
    </PageContainer>
  );
}

function TicketAbout({
  details,
  ticket,
  labels,
}: {
  details: JiraTicketDetails;
  ticket: JiraTicket;
  labels: string[];
}) {
  return (
    <Card className="flex flex-col gap-3 p-4 text-sm">
      <TicketSummary summary={details.summary} isComing={details.summary_is_coming} />
      {ticket.status && <Badge variant="outline" className="self-start">{ticket.status}</Badge>}
      <p className="text-muted-foreground">{ticket.summary}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
        <dt className="text-muted-foreground">Project</dt>
        <dd className="min-w-0 [overflow-wrap:anywhere]">{details.source_name}</dd>
        {ticket.updated_at && (
          <>
            <dt className="text-muted-foreground">Changed</dt>
            <dd>{formatRelative(ticket.updated_at)}</dd>
          </>
        )}
        {labels.length > 0 && (
          <>
            <dt className="text-muted-foreground">Labels</dt>
            <dd className="min-w-0 [overflow-wrap:anywhere]">{labels.join(", ")}</dd>
          </>
        )}
      </dl>
    </Card>
  );
}

/** After this time something is probably wrong, so an older summary is better than none. */
const SUMMARY_WAIT_MS = 60_000;

function TicketSummary({ summary, isComing }: { summary: string | null; isComing: boolean }) {
  const [isLate, setIsLate] = useState(false);
  useEffect(() => {
    if (!isComing) return;
    const timer = setTimeout(() => setIsLate(true), SUMMARY_WAIT_MS);
    return () => {
      clearTimeout(timer);
      setIsLate(false);
    };
  }, [isComing]);

  const isLoading = isComing && !isLate;
  if (!summary && !isLoading) return null;
  return (
    <div aria-busy={isLoading}>
      <h2 className="font-semibold">Summary</h2>
      {isLoading ? (
        <TextLoader label="Writing a summary" className="mt-3 mb-1" />
      ) : (
        <div className="mt-1">
          <AssistantMarkdown content={summary ?? ""} citations={[]} variant="summary" />
          {isComing && <p className="mt-2 text-xs text-muted-foreground">The ticket has changed since this summary.</p>}
        </div>
      )}
    </div>
  );
}

function TicketConnections({ projectId, connections }: { projectId: string; connections: JiraConnection[] }) {
  if (connections.length === 0) return null;
  return (
    <Card className="flex flex-col gap-3 p-4 text-sm">
      <h2 className="font-semibold">Connected</h2>
      <ul className="flex flex-col gap-2">
        {connections.map((connection) => {
          const [outgoing, incoming] = CONNECTIONS[connection.kind] ?? ["Related to", "Related to"];
          const to = connection.ticket_id
            ? `/projects/${projectId}/files/t/${connection.ticket_id}`
            : `/projects/${projectId}/files/${connection.file_id}`;
          return (
            <li key={`${connection.kind}:${connection.outgoing}:${to}:${connection.title}`}>
              <p className="text-xs text-muted-foreground">{connection.outgoing ? outgoing : incoming}</p>
              <Link to={to} className="hover:underline [overflow-wrap:anywhere]">{connection.title}</Link>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function TicketText({ saved, text }: { saved: string; text: ReturnType<typeof useJiraTicketText> }) {
  if (text.error?.status === 404) {
    return (
      <Card className="p-6">
        <p role="alert" className="text-sm">Your Jira account can no longer open this ticket.</p>
      </Card>
    );
  }
  const description = text.data?.description ?? saved;
  const comments = text.data?.comments ?? [];
  const hasMore = text.data?.has_more_comments ?? false;
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <Card className="p-6">
        {description ? (
          <DocumentText filename="ticket.md" content={description} />
        ) : text.isPending ? (
          <TextLoader label="Loading the description" lines={4} />
        ) : (
          <p className="text-sm text-muted-foreground">No description.</p>
        )}
      </Card>
      {text.isPending && (
        <Card className="p-6">
          <TextLoader label="Loading the comments" lines={3} />
        </Card>
      )}
      {text.isError && !text.data && (
        <Card className="flex flex-col items-start gap-3 p-6">
          <p role="alert" className="text-sm">
            Jira could not be read now, so the comments are missing and the rest is from the last sync.{" "}
            {text.error.detail()}
          </p>
          <Button variant="outline" size="sm" disabled={text.isFetching} onClick={() => void text.refetch()}>
            Try again
          </Button>
        </Card>
      )}
      {(comments.length > 0 || hasMore) && (
        <Card className="p-6">
          <h2 className="text-sm font-semibold">Comments</h2>
          <ul className="mt-3 divide-y">
            {comments.map((comment, index) => (
              <li key={index} className="py-4 first:pt-0 last:pb-0">
                <p className="mb-2 text-xs text-muted-foreground">
                  {comment.author || "Unknown"}
                  {comment.created_at && ` · ${formatRelative(comment.created_at)}`}
                </p>
                <DocumentText filename="comment.md" content={comment.text} />
              </li>
            ))}
          </ul>
          {hasMore && <p className="mt-4 text-xs text-muted-foreground">Jira has more comments on this ticket.</p>}
        </Card>
      )}
    </div>
  );
}
