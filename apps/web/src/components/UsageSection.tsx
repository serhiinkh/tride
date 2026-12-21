import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import { useAdminUsage, useUsageProjects } from "@/hooks/useAdminUsage";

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

function coverage(known: number, total: number) {
  return known === total ? "All calls included" : `Known for ${number.format(known)} of ${number.format(total)} calls`;
}

export function UsageSection() {
  const [days, setDays] = useState(30);
  const [project, setProject] = useState("all");
  const projects = useUsageProjects();
  const usage = useAdminUsage(project, days);
  const totals = usage.data?.totals;

  return (
    <section className="@container flex flex-col gap-4" aria-labelledby="usage-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="usage-heading" className="text-base font-semibold">Usage</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Model tokens, estimated cost, and call latency across Tride.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Select value={project} onValueChange={setProject}>
            <SelectTrigger aria-label="Usage project" className="w-48"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectGroup>
                <SelectItem value="all">All usage</SelectItem>
                <SelectItem value="unattributed">Unattributed calls</SelectItem>
                {projects.data?.map((item) => <SelectItem key={item.id} value={item.id}>{item.name}</SelectItem>)}
              </SelectGroup>
            </SelectContent>
          </Select>
          <Select value={String(days)} onValueChange={(value) => setDays(Number(value))}>
            <SelectTrigger aria-label="Usage period" className="w-36"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectGroup>
              <SelectItem value="7">Last 7 days</SelectItem>
              <SelectItem value="30">Last 30 days</SelectItem>
              <SelectItem value="90">Last 90 days</SelectItem>
              </SelectGroup>
            </SelectContent>
          </Select>
          <Button variant="outline" disabled={usage.isFetching || projects.isFetching} onClick={() => { void usage.refetch(); void projects.refetch(); }}>
            {usage.isFetching ? "Refreshing…" : "Refresh"}
          </Button>
        </div>
      </div>

      {projects.isError && <p className="text-xs text-destructive" role="alert">Could not load the project filter. Refresh to try again.</p>}

      {usage.isPending ? (
        <Card className="p-6 text-sm text-muted-foreground" role="status">Loading usage…</Card>
      ) : usage.isError ? (
        <Card className="flex flex-col items-start gap-3 p-6" role="alert">
          <p className="text-sm">Could not load usage. Please try again.</p>
          <Button variant="outline" onClick={() => void usage.refetch()}>Try again</Button>
        </Card>
      ) : totals && totals.request_count === 0 ? (
        <Card className="flex flex-col gap-1 p-6">
          <h3 className="text-sm font-medium">No usage in this period</h3>
          <p className="text-xs text-muted-foreground">
            Usage appears after model calls such as chats and file processing. Earlier calls are not backfilled.
          </p>
          {project === "all" && <p className="text-xs text-muted-foreground">System totals include unattributed calls and usage from deleted projects.</p>}
        </Card>
      ) : totals && usage.data ? (
        <>
          <Card className="grid divide-y @min-[32rem]:grid-cols-3 @min-[32rem]:divide-x @min-[32rem]:divide-y-0">
            <Metric label="Tokens" value={tokens(totals.total_tokens)} detail={coverage(totals.usage_available_count, totals.request_count)} />
            <Metric label="Estimated cost (USD)" value={cost(totals.estimated_cost_usd)} detail={coverage(totals.cost_available_count, totals.request_count)} />
            <Metric label="Average latency" value={latency(totals.avg_latency_ms)} detail="Full duration per call, including streaming" />
          </Card>
          <p className="text-xs text-muted-foreground">
            {number.format(totals.request_count)} calls · {number.format(totals.successful_count)} successful · {number.format(totals.failed_count)} failed · {number.format(totals.cancelled_count)} cancelled. Retries count as separate calls.
          </p>
          <Card className="overflow-hidden">
            <div className="border-b px-4 py-3"><h3 className="text-sm font-medium">By model</h3></div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[36rem] text-left text-xs">
                <caption className="sr-only">Model usage for the last {days} days</caption>
                <thead className="border-b text-muted-foreground">
                  <tr>
                    <th scope="col" className="px-4 py-3 font-medium">Model</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Calls</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Tokens</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Est. cost (USD)</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Avg. latency</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {usage.data.models.map((row) => (
                    <tr key={JSON.stringify([row.provider, row.model, row.route, row.kind])}>
                      <th scope="row" className="min-w-40 max-w-64 px-4 py-3 font-normal">
                        <div className="break-words font-medium">{row.model}</div>
                        <div className="mt-1 text-muted-foreground">{row.provider} · {row.route === "gateway" ? "Gateway" : "Direct"} · {row.kind === "embedding" ? "Embedding" : "Generation"}</div>
                      </th>
                      <td className="px-4 py-3 text-right tabular-nums">{number.format(row.request_count)}</td>
                      <td className="whitespace-nowrap px-4 py-3 text-right tabular-nums">
                        {tokens(row.total_tokens)}
                        {row.usage_available_count !== row.request_count && <div className="mt-1 text-muted-foreground">{row.usage_available_count}/{row.request_count} calls</div>}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-right tabular-nums">
                        {cost(row.estimated_cost_usd)}
                        {row.cost_available_count !== row.request_count && <div className="mt-1 text-muted-foreground">{row.cost_available_count}/{row.request_count} calls</div>}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-right tabular-nums">{latency(row.avg_latency_ms)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <p className="text-xs leading-relaxed text-muted-foreground">
            Totals include recorded calls only. Missing token counts and unsupported prices are unavailable.
            Costs use published rates and may differ from your bill. Latency includes all recorded attempts.
          </p>
        </>
      ) : null}
    </section>
  );
}

function Metric({ label, value, detail }: { label: string; value: string; detail: string }) {
  return <div className="min-w-0 p-4">
    <p className="text-xs text-muted-foreground">{label}</p>
    <p className="mt-2 text-xl font-semibold tracking-tight tabular-nums">{value}</p>
    <p className="mt-1 text-xs text-muted-foreground">{detail}</p>
  </div>;
}
