import {
  BarChart3,
  FileText,
  FolderPlus,
  MessageSquare,
  PieChart,
  TrendingUp,
  type LucideIcon,
} from "lucide-react";
import { type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { PageContainer } from "@/components/PageContainer";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { useChats } from "@/hooks/useChats";
import { useFiles } from "@/hooks/useFiles";
import { useProject } from "@/hooks/useProjects";
import { type ProjectFile } from "@/lib/api";

type ChartDatum = {
  label: string;
  value: number;
};

type FreshnessDatum = ChartDatum & {
  tone: "success" | "warning" | "muted";
};

export function DashboardPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const project = useProject(projectId);
  const files = useFiles(projectId);
  const chats = useChats(projectId);

  if (project.isLoading || files.isLoading || chats.isLoading) {
    return (
      <PageContainer>
        <DashboardSkeleton />
      </PageContainer>
    );
  }

  if (project.isError || !project.data || !projectId) {
    return (
      <PageContainer>
        <Card className="p-6">
          <p className="text-sm text-destructive">
            Failed to load project dashboard:{" "}
            {project.error?.message ?? "project not found"}
          </p>
        </Card>
      </PageContainer>
    );
  }

  if (files.isError || chats.isError) {
    return (
      <PageContainer>
        <Card className="flex flex-col items-start gap-3 p-6" role="alert">
          <h1 className="text-base font-semibold">Unable to load project activity</h1>
          <p className="text-sm text-muted-foreground">
            Try again to see your sources and chat activity.
          </p>
          <Button
            variant="outline"
            onClick={() => {
              void files.refetch();
              void chats.refetch();
            }}
          >
            Try again
          </Button>
        </Card>
      </PageContainer>
    );
  }

  const activeProjectFiles = activeFiles(files.data ?? []);
  const isEmpty = activeProjectFiles.length === 0 && chats.data?.length === 0;
  const fileGrowth = weeklyCounts(activeProjectFiles, (file) => file.created_at);
  const chatTrend = weeklyCounts(chats.data ?? [], (chat) => chat.updated_at);
  const categoryData = knowledgeCategories(activeProjectFiles).slice(0, 6);
  const freshness = freshnessBuckets(activeProjectFiles);

  return (
    <PageContainer>
      <div className="flex flex-col gap-6">
        <div>
          <h1 className="truncate text-2xl font-semibold tracking-tight">
            {project.data.name}
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
            {project.data.description || "Your project's knowledge and activity."}
          </p>
        </div>

        {isEmpty ? (
          <Empty className="border py-12">
            <EmptyHeader>
              <EmptyMedia><FolderPlus aria-hidden="true" /></EmptyMedia>
              <EmptyTitle>Start with your first source</EmptyTitle>
              <EmptyDescription>
                Add documents to build your project's knowledge. Once they're
                ready, you can ask questions in Chat.
              </EmptyDescription>
            </EmptyHeader>
            <EmptyContent>
              <Button asChild>
                <Link to={`/projects/${project.data.slug}/files`}>
                  <FolderPlus data-icon="inline-start" aria-hidden="true" />
                  Add sources
                </Link>
              </Button>
            </EmptyContent>
          </Empty>
        ) : (
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            <ChartCard
              title="Knowledge Base Growth Over Time"
              description={`${activeProjectFiles.length} active file${plural(activeProjectFiles.length)}`}
              icon={TrendingUp}
            >
              <VerticalBarChart data={fileGrowth} emptyLabel="No file growth yet" />
            </ChartCard>
            <ChartCard
              title="Chat Activity Trend"
              description={`${chats.data?.length ?? 0} total chat${plural(chats.data?.length ?? 0)}`}
              icon={BarChart3}
            >
              <VerticalBarChart data={chatTrend} emptyLabel="No chat activity yet" />
            </ChartCard>
            <ChartCard
              title="Knowledge Categories"
              description="Based on generated file labels"
              icon={FileText}
            >
              <HorizontalBarChart data={categoryData} emptyLabel="No labels generated yet" />
            </ChartCard>
            <ChartCard
              title="File Age Status"
              description="Based on when files were added to this project"
              icon={PieChart}
            >
              <FreshnessChart data={freshness} />
            </ChartCard>
            <ChartCard
              title="Assistant Coverage"
              description="Files available to answer project questions"
              icon={MessageSquare}
            >
              <HorizontalBarChart
                data={assistantCoverage(activeProjectFiles)}
                emptyLabel="No ingested files yet"
              />
            </ChartCard>
          </div>
        )}
      </div>
    </PageContainer>
  );
}

function ChartCard({
  title,
  description,
  icon: Icon,
  children,
}: {
  title: string;
  description: string;
  icon: LucideIcon;
  children: ReactNode;
}) {
  return (
    <Card className="p-4">
      <div className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
          <p className="mt-1 text-xs text-muted-foreground">{description}</p>
        </div>
        <div className="flex size-8 shrink-0 items-center justify-center rounded-md border bg-muted/30 text-muted-foreground">
          <Icon className="size-4" />
        </div>
      </div>
      {children}
    </Card>
  );
}

function VerticalBarChart({
  data,
  emptyLabel,
}: {
  data: ChartDatum[];
  emptyLabel: string;
}) {
  const max = Math.max(1, ...data.map((item) => item.value));
  const hasData = data.some((item) => item.value > 0);
  if (!hasData) return <EmptyChart label={emptyLabel} />;

  return (
    <div className="flex h-44 items-end gap-2">
      {data.map((item) => {
        const height = Math.max(8, Math.round((item.value / max) * 132));
        return (
          <div key={item.label} className="flex min-w-0 flex-1 flex-col items-center gap-2">
            <div className="flex h-32 w-full items-end rounded bg-muted/25 px-1">
              <div
                className="w-full rounded-t bg-primary/75"
                style={{ height }}
                title={`${item.label}: ${item.value}`}
              />
            </div>
            <span className="w-full truncate text-center text-[11px] text-muted-foreground">
              {item.label}
            </span>
          </div>
        );
      })}
    </div>
  );
}

function HorizontalBarChart({
  data,
  emptyLabel,
}: {
  data: ChartDatum[];
  emptyLabel: string;
}) {
  const max = Math.max(1, ...data.map((item) => item.value));
  const hasData = data.some((item) => item.value > 0);
  if (!hasData) return <EmptyChart label={emptyLabel} />;

  return (
    <div className="space-y-3">
      {data.map((item) => (
        <div
          key={item.label}
          className="grid grid-cols-[minmax(96px,0.45fr)_1fr_auto] items-center gap-3"
        >
          <div className="truncate text-sm text-muted-foreground">{item.label}</div>
          <div className="h-2 overflow-hidden rounded bg-muted">
            <div
              className="h-full rounded bg-primary/75"
              style={{ width: `${Math.max(4, (item.value / max) * 100)}%` }}
              title={`${item.label}: ${item.value}`}
            />
          </div>
          <div className="w-8 text-right text-sm tabular-nums">{item.value}</div>
        </div>
      ))}
    </div>
  );
}

function FreshnessChart({ data }: { data: FreshnessDatum[] }) {
  const total = data.reduce((sum, item) => sum + item.value, 0);
  if (total === 0) return <EmptyChart label="No files to classify yet" />;

  return (
    <div className="space-y-4">
      <div className="flex h-3 overflow-hidden rounded bg-muted">
        {data.map((item) => (
          <div
            key={item.label}
            className={freshnessToneClass(item.tone)}
            style={{ width: `${(item.value / total) * 100}%` }}
            title={`${item.label}: ${item.value}`}
          />
        ))}
      </div>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        {data.map((item) => (
          <div key={item.label} className="rounded-md border bg-muted/20 px-3 py-2">
            <p className="text-sm font-semibold tabular-nums">{item.value}</p>
            <p className="mt-0.5 text-xs text-muted-foreground">{item.label}</p>
          </div>
        ))}
      </div>
    </div>
  );
}

function EmptyChart({ label }: { label: string }) {
  return (
    <div className="flex h-44 items-center justify-center rounded-md border border-dashed bg-muted/10 px-4 text-center text-sm text-muted-foreground">
      {label}
    </div>
  );
}

function DashboardSkeleton() {
  return (
    <div className="space-y-4">
      <Card className="h-24 animate-pulse bg-muted/30" />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        {[0, 1, 2, 3].map((item) => (
          <Card key={item} className="h-64 animate-pulse bg-muted/30" />
        ))}
      </div>
    </div>
  );
}

function activeFiles(files: ProjectFile[]) {
  return files.filter((file) => !file.archived_at);
}

function weeklyCounts<T>(items: T[], getDate: (item: T) => string): ChartDatum[] {
  const weeks = lastWeeks(8);
  const counts = new Map(weeks.map((week) => [week.key, 0]));
  for (const item of items) {
    const key = weekKey(new Date(getDate(item)));
    if (counts.has(key)) counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  return weeks.map((week) => ({
    label: week.label,
    value: counts.get(week.key) ?? 0,
  }));
}

function lastWeeks(count: number) {
  const end = startOfWeek(new Date());
  return Array.from({ length: count }, (_, index) => {
    const date = new Date(end);
    date.setDate(end.getDate() - (count - index - 1) * 7);
    return {
      key: weekKey(date),
      label: date.toLocaleDateString(undefined, { month: "short", day: "numeric" }),
    };
  });
}

function startOfWeek(date: Date) {
  const start = new Date(date);
  start.setHours(0, 0, 0, 0);
  start.setDate(start.getDate() - start.getDay());
  return start;
}

function weekKey(date: Date) {
  return startOfWeek(date).toISOString().slice(0, 10);
}

function knowledgeCategories(files: ProjectFile[]): ChartDatum[] {
  const counts = new Map<string, number>();
  for (const file of files) {
    const label =
      file.attachments
        .map((attachment) => attachment.label)
        .find((value): value is string => Boolean(value)) ?? "Unlabeled";
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  return [...counts.entries()]
    .map(([label, value]) => ({ label, value }))
    .sort((a, b) => b.value - a.value || a.label.localeCompare(b.label));
}

function freshnessBuckets(files: ProjectFile[]): FreshnessDatum[] {
  const now = Date.now();
  const buckets: FreshnessDatum[] = [
    { label: "Last 30 days", value: 0, tone: "success" },
    { label: "Last 90 days", value: 0, tone: "warning" },
    { label: "Older", value: 0, tone: "muted" },
  ];
  for (const file of files) {
    const ageDays = (now - new Date(file.created_at).getTime()) / (24 * 60 * 60 * 1000);
    if (ageDays <= 30) buckets[0].value += 1;
    else if (ageDays <= 90) buckets[1].value += 1;
    else buckets[2].value += 1;
  }
  return buckets;
}

function assistantCoverage(files: ProjectFile[]): ChartDatum[] {
  let ready = 0;
  let ingesting = 0;
  let failed = 0;
  for (const file of files) {
    if (file.attachments.some((attachment) => attachment.status === "failed")) {
      failed += 1;
    } else if (
      file.attachments.some((attachment) => attachment.status === "in_progress")
    ) {
      ingesting += 1;
    } else {
      ready += 1;
    }
  }
  return [
    { label: "Ready", value: ready },
    { label: "Ingesting", value: ingesting },
    { label: "Failed", value: failed },
  ];
}

function plural(count: number) {
  return count === 1 ? "" : "s";
}

function freshnessToneClass(tone: FreshnessDatum["tone"]) {
  if (tone === "success") return "bg-success";
  if (tone === "warning") return "bg-warning";
  return "bg-muted-foreground/45";
}
