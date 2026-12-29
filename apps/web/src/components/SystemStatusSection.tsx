import { HelpTooltip } from "@/components/HelpTooltip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useSystemStatus } from "@/hooks/useSystemStatus";
import type { FailedJob, SystemStatus } from "@/lib/api";
import { queueSummary, reasonLabel, taskLabel } from "@/lib/systemStatus";
import { formatRelative } from "@/lib/utils";

const COMMIT_URL = "https://github.com/serhiinkh/tride/commit/";

export function SystemStatusSection() {
  const status = useSystemStatus();
  return (
    <section className="space-y-4" aria-labelledby="status-heading">
      <div>
        <h2 id="status-heading" className="text-base font-semibold">System</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">
          The installed version and background jobs.
        </p>
      </div>
      {status.data ? (
        <>
          <Version status={status.data} />
          <Queue status={status.data} />
          {status.data.failed.length > 0 && (
            <FailedJobs jobs={status.data.failed} total={status.data.failed_count} />
          )}
        </>
      ) : status.isError ? (
        <Card className="p-4 text-sm text-destructive">Failed to load the status: {status.error.detail()}</Card>
      ) : (
        <Card className="h-20 animate-pulse bg-muted/20" />
      )}
    </section>
  );
}

function Version({ status: { commit, local_changes } }: { status: SystemStatus }) {
  return (
    <Card className="flex flex-wrap items-center justify-between gap-2 p-4">
      <div>
        <h3 className="text-sm font-semibold">Version</h3>
        <p className="mt-1 text-sm text-muted-foreground">
          {commit ? <span className="break-all font-mono">{commit}</span> : "Unknown"}
          {local_changes && " with local changes"}
        </p>
      </div>
      {commit && (
        <Button asChild variant="outline" size="sm">
          <a href={COMMIT_URL + commit} target="_blank" rel="noreferrer">View on GitHub</a>
        </Button>
      )}
    </Card>
  );
}

function Queue({ status }: { status: SystemStatus }) {
  return (
    <Card className="p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold">Background jobs</h3>
        {status.worker_missing && <Badge variant="warning">Needs attention</Badge>}
      </div>
      <p className="mt-1 text-sm text-muted-foreground">{queueSummary(status)}</p>
      {status.worker_missing && (
        <p className="mt-1 text-xs text-muted-foreground" role="alert">
          No worker seems to be running. Jobs wait until one is started, and none are lost.
        </p>
      )}
    </Card>
  );
}

function FailedJobs({ jobs, total }: { jobs: FailedJob[]; total: number }) {
  return (
    <Card className="overflow-hidden p-0">
      <div className="flex items-center gap-1 border-b px-4 py-3">
        <h3 className="text-sm font-semibold">Failed jobs ({total})</h3>
        <HelpTooltip
          label="About failed jobs"
          text="Tride tried these several times and stopped. A file can be retried in its project. Most other jobs start again by themselves. A job leaves this list when it works, or after 30 days. The server log has the details."
        />
      </div>
      <ul className="divide-y">
        {jobs.map((job) => (
          <li key={job.id} className="px-4 py-3">
            <p className="text-sm font-medium">{taskLabel(job.task)}</p>
            <p className="mt-0.5 break-words text-xs text-muted-foreground">
              {job.project_name && <>{job.project_name} · </>}
              <time dateTime={job.failed_at} title={new Date(job.failed_at).toLocaleString()}>
                {formatRelative(job.failed_at)}
              </time>
              {" · "}{reasonLabel(job.reason)}
            </p>
          </li>
        ))}
      </ul>
      {total > jobs.length && (
        <p className="border-t px-4 py-3 text-xs text-muted-foreground">Showing the newest {jobs.length}.</p>
      )}
    </Card>
  );
}
