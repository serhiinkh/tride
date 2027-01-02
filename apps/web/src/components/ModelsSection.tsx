import { useState, type ReactNode } from "react";
import { CircleHelp } from "lucide-react";
import * as Popover from "@radix-ui/react-popover";

import { EmbeddingModel } from "@/components/EmbeddingModel";
import { ModelChoices } from "@/components/ModelChoices";
import { ModelStates } from "@/components/ModelStates";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAdminUsage, useUsageProjects } from "@/hooks/useAdminUsage";
import type { UsageMetrics, UsageReport } from "@/lib/api";

const number = new Intl.NumberFormat(undefined);
const dollars = new Intl.NumberFormat(undefined, {
  style: "currency", currency: "USD", currencyDisplay: "narrowSymbol", minimumFractionDigits: 2, maximumFractionDigits: 6,
});

function tokens(value: number | null) {
  return value === null ? "Unavailable" : number.format(value);
}

function cost(value: string | null) {
  if (value === null) return "Unavailable";
  const amount = Number(value);
  return amount > 0 && amount < 0.000001 ? "< $0.000001" : dollars.format(amount);
}

function latency(value: number | null) {
  if (value === null) return "Unavailable";
  return value < 1000 ? `${Math.round(value)} ms` : `${(value / 1000).toFixed(2)} s`;
}

function requests(count: number) {
  return `${number.format(count)} ${count === 1 ? "request" : "requests"}`;
}

const activities = {
  answer_generation: { title: "Answer generation", description: "Writing answers from retrieved knowledge." },
  answer_planning: { title: "Answer planning", description: "Deciding how to approach a question and which documents to check." },
  document_connections: { title: "Connections", description: "Finding documents that belong together." },
  citation_checks: { title: "Citation checks", description: "Comparing answers with their sources." },
  search_embeddings: { title: "Search embeddings", description: "Preparing search queries to find relevant content." },
  search_rewrite: { title: "Search query rewriting", description: "Refining queries to improve retrieval." },
  document_embeddings: { title: "Document embeddings", description: "Making document content searchable." },
  document_summaries: { title: "Summaries and tags", description: "Summarizing documents and assigning tags." },
  project_introductions: { title: "Project introductions", description: "Generating the welcome overview and suggested questions." },
  other: { title: "Other requests", description: "Other recorded AI requests, including test calls." },
} as const;

function AvailabilityHelp({ label, explanation }: { label: string; explanation: string }) {
  return <Popover.Root>
    <Popover.Trigger asChild>
      <Button type="button" variant="ghost" size="icon" className="size-7 shrink-0 text-muted-foreground" aria-label={label}>
        <CircleHelp className="size-3.5" aria-hidden="true" />
      </Button>
    </Popover.Trigger>
    <Popover.Portal>
      <Popover.Content sideOffset={4} collisionPadding={12} aria-label={label} className="max-w-72 rounded-md border bg-popover p-3 text-left text-xs leading-relaxed text-popover-foreground shadow-md focus:outline-none">
        {explanation}
      </Popover.Content>
    </Popover.Portal>
  </Popover.Root>;
}

function CostCell({ metrics, subject }: { metrics: UsageMetrics; subject: string }) {
  const missing = metrics.request_count - metrics.cost_available_count;
  const incomplete = metrics.cost_missing_usage_count ?? 0;
  const unpriced = metrics.cost_missing_pricing_count ?? 0;
  const failed = metrics.cost_failed_request_count ?? 0;
  const reasons = [
    incomplete > 0 ? `Token usage is missing or incomplete for ${requests(incomplete)}.` : "",
    unpriced > 0 ? `Pricing is unavailable for ${requests(unpriced)}.` : "",
    failed > 0 ? `${requests(failed)} failed or were cancelled and have no cost estimate.` : "",
    missing > incomplete + unpriced + failed ? `No cost estimate was recorded for ${requests(missing - incomplete - unpriced - failed)}.` : "",
  ].filter(Boolean);
  return <div className="inline-flex items-center gap-1">
    <span className="whitespace-nowrap tabular-nums">{cost(metrics.estimated_cost_usd)}</span>
    {missing > 0 && <AvailabilityHelp label={`Cost information for ${subject}`} explanation={`${metrics.estimated_cost_usd !== null ? "This estimate excludes requests without a calculable cost. " : ""}${reasons.join(" ")}`} />}
  </div>;
}

function TokenCell({ metrics, subject }: { metrics: UsageMetrics; subject: string }) {
  const missing = metrics.request_count - metrics.usage_available_count;
  return <div className="inline-flex items-center gap-1">
    <span className="whitespace-nowrap tabular-nums">{tokens(metrics.total_tokens)}</span>
    {missing > 0 && <AvailabilityHelp label={`Token usage information for ${subject}`} explanation={`${metrics.total_tokens !== null ? "This total excludes requests without token usage. " : ""}Token usage is unavailable for ${requests(missing)}.`} />}
  </div>;
}

type ModelUsage = UsageReport["models"][number];

function modelKey(row: ModelUsage) {
  return JSON.stringify([row.provider, row.model, row.route, row.kind]);
}

function modelDetails(row: ModelUsage) {
  return `${row.provider} · ${row.route === "gateway" ? "Gateway" : "Direct"} · ${row.kind === "embedding" ? "Embedding" : "Generation"}`;
}

/** One table row as a list, for places too narrow for the table. */
function MetricList({ items }: { items: [label: string, value: ReactNode][] }) {
  return <dl className="mt-2 flex flex-col gap-1 text-xs">
    {items.map(([label, value]) => <div key={label} className="flex min-h-7 items-center justify-between gap-3">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="text-right tabular-nums">{value}</dd>
    </div>)}
  </dl>;
}

export function ModelsSection() {
  const [days, setDays] = useState(30);
  const [project, setProject] = useState("all");
  const projects = useUsageProjects();
  const usage = useAdminUsage(project, days);
  const totals = usage.data?.totals;
  const activityRows = (usage.data?.activities ?? []).filter((item) => item.request_count > 0);

  return (
    <section className="flex flex-col gap-5" aria-labelledby="models-heading">
      <div>
        <h2 id="models-heading" className="text-base font-semibold">Models</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">
          Which AI models Tride uses, whether they work and how much they are used.
        </p>
      </div>
      <ModelStates />
      <ModelChoices />
      <EmbeddingModel />
      <h3 className="text-sm font-semibold">Usage</h3>
      <div className="flex flex-wrap items-center gap-2">
        <Select value={project} onValueChange={setProject}>
          <SelectTrigger aria-label="Usage project" className="w-48"><SelectValue /></SelectTrigger>
          <SelectContent><SelectGroup>
            <SelectItem value="all">All usage</SelectItem>
            <SelectItem value="unattributed">Without a project</SelectItem>
            {projects.data?.map((item) => <SelectItem key={item.id} value={item.id}>{item.name}</SelectItem>)}
          </SelectGroup></SelectContent>
        </Select>
        <Select value={String(days)} onValueChange={(value) => setDays(Number(value))}>
          <SelectTrigger aria-label="Usage period" className="w-36"><SelectValue /></SelectTrigger>
          <SelectContent><SelectGroup>
            <SelectItem value="7">Last 7 days</SelectItem>
            <SelectItem value="30">Last 30 days</SelectItem>
            <SelectItem value="90">Last 90 days</SelectItem>
          </SelectGroup></SelectContent>
        </Select>
        <Button variant="outline" disabled={usage.isFetching || projects.isFetching} onClick={() => { void usage.refetch(); void projects.refetch(); }}>
          {usage.isFetching ? "Refreshing…" : "Refresh"}
        </Button>
      </div>
      {projects.isError && <p className="text-xs text-destructive" role="alert">Could not load projects. Refresh to try again.</p>}
      {usage.isPending ? (
        <Card className="p-6 text-sm text-muted-foreground" role="status">Loading usage…</Card>
      ) : usage.isError ? (
        <Card className="flex flex-col items-start gap-3 p-6" role="alert">
          <p className="text-sm">Could not load the usage. Please try again.</p>
          <Button variant="outline" onClick={() => void usage.refetch()}>Try again</Button>
        </Card>
      ) : totals && totals.request_count === 0 ? (
        <Card className="flex flex-col gap-2 p-6">
          <h3 className="text-sm font-medium">No requests in this period</h3>
        </Card>
      ) : totals && usage.data ? (
        <>
          <Card className="@container/activity overflow-hidden">
            <ul className="divide-y @3xl/activity:hidden" aria-label={`Usage for the last ${days} days`}>
              {activityRows.map((item) => (
                <li key={item.activity} className="px-4 py-3">
                  <p className="text-sm font-medium">{activities[item.activity].title}</p>
                  <MetricList items={[
                    ["Requests", number.format(item.request_count)],
                    ...(item.failed_count > 0 ? [["Failed", number.format(item.failed_count)] as [string, ReactNode]] : []),
                    ...(item.cancelled_count > 0 ? [["Cancelled", number.format(item.cancelled_count)] as [string, ReactNode]] : []),
                    ["Avg. request time", latency(item.avg_latency_ms)],
                    ["Estimated cost (USD)", <CostCell metrics={item} subject={activities[item.activity].title} />],
                  ]} />
                </li>
              ))}
            </ul>
            <div className="hidden overflow-x-auto @3xl/activity:block" tabIndex={0} role="region" aria-label="Usage table">
              <table className="w-full min-w-[42rem] text-left text-sm">
                <caption className="sr-only">Usage for the last {days} days</caption>
                <thead className="border-b text-xs text-muted-foreground">
                  <tr>
                    <th scope="col" className="px-4 py-3 font-medium">Activity</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Requests</th>
                    <th scope="col" className="whitespace-nowrap px-4 py-3 text-right font-medium">Avg. request time</th>
                    <th scope="col" className="px-4 py-3 font-medium">Estimated cost (USD)</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {activityRows.map((item) => (
                    <tr key={item.activity}>
                      <th scope="row" className="min-w-52 px-4 py-4 font-normal align-top">
                        <div className="font-medium">{activities[item.activity].title}</div>
                      </th>
                      <td className="px-4 py-4 text-right align-top tabular-nums">
                        {number.format(item.request_count)}
                        {item.failed_count > 0 && <p className="mt-1 whitespace-nowrap text-xs text-muted-foreground">{number.format(item.failed_count)} failed</p>}
                        {item.cancelled_count > 0 && <p className="mt-1 whitespace-nowrap text-xs text-muted-foreground">{number.format(item.cancelled_count)} cancelled</p>}
                      </td>
                      <td className="whitespace-nowrap px-4 py-4 text-right align-top tabular-nums">{latency(item.avg_latency_ms)}</td>
                      <td className="min-w-52 px-4 py-4 align-top"><CostCell metrics={item} subject={activities[item.activity].title} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <section className="flex min-w-0 flex-col gap-4" aria-label="Request details">
              <div>
                <p className="mb-1 text-xs font-medium text-muted-foreground">Recorded tokens</p>
                <TokenCell metrics={totals} subject="all recorded requests" />
              </div>
          <Card className="@container/activity overflow-hidden">
            <div className="border-b px-4 py-3"><h3 className="text-sm font-medium">By model</h3></div>
            <ul className="divide-y @3xl/activity:hidden" aria-label={`Model requests for the last ${days} days`}>
              {usage.data.models.map((row) => (
                <li key={modelKey(row)} className="px-4 py-3">
                  <p className="break-words text-sm font-medium">{row.model}</p>
                  <p className="mt-1 text-xs text-muted-foreground">{modelDetails(row)}</p>
                  <MetricList items={[
                    ["Requests", number.format(row.request_count)],
                    ["Tokens", <TokenCell metrics={row} subject={row.model} />],
                    ["Est. cost (USD)", <CostCell metrics={row} subject={row.model} />],
                    ["Avg. request time", latency(row.avg_latency_ms)],
                  ]} />
                </li>
              ))}
            </ul>
            <div className="hidden overflow-x-auto @3xl/activity:block">
              <table className="w-full min-w-[36rem] text-left text-xs">
                <caption className="sr-only">Model requests for the last {days} days</caption>
                <thead className="border-b text-muted-foreground">
                  <tr>
                    <th scope="col" className="px-4 py-3 font-medium">Model</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Requests</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Tokens</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Est. cost (USD)</th>
                    <th scope="col" className="whitespace-nowrap px-4 py-3 text-right font-medium">Avg. request time</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {usage.data.models.map((row) => (
                    <tr key={modelKey(row)}>
                      <th scope="row" className="min-w-40 max-w-64 px-4 py-3 font-normal">
                        <div className="break-words font-medium">{row.model}</div>
                        <div className="mt-1 text-muted-foreground">{modelDetails(row)}</div>
                      </th>
                      <td className="px-4 py-3 text-right tabular-nums">{number.format(row.request_count)}</td>
                      <td className="min-w-44 px-4 py-3 text-right align-top"><TokenCell metrics={row} subject={row.model} /></td>
                      <td className="min-w-52 px-4 py-3 text-right align-top"><CostCell metrics={row} subject={row.model} /></td>
                      <td className="whitespace-nowrap px-4 py-3 text-right tabular-nums">{latency(row.avg_latency_ms)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          </section>
        </>
      ) : null}
    </section>
  );
}
