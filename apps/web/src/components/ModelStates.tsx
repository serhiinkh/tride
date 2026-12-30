import { HelpTooltip } from "@/components/HelpTooltip";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { useModelStates } from "@/hooks/useAdminUsage";
import type { ModelState } from "@/lib/api";
import { MODEL_USE, modelProblem, NO_RESIDENCY } from "@/lib/modelState";
import { formatRelative } from "@/lib/utils";

/** Whether the models answer. */
export function ModelStates() {
  const states = useModelStates();
  return (
    <Card className="overflow-hidden p-0">
      <div className="flex items-center gap-1 border-b px-4 py-3">
        <h3 className="text-sm font-semibold">Status</h3>
        <HelpTooltip
          label="About the status"
          text="This shows how the latest requests went. After 3 failures in a row, you see a warning. It disappears as soon as a request works again."
        />
      </div>
      {states.data ? (
        states.data.length ? (
          <ul className="divide-y">
            {states.data.map((state) => <ModelStateRow key={state.kind} state={state} />)}
          </ul>
        ) : (
          <p className="px-4 py-3 text-sm text-muted-foreground">No requests yet</p>
        )
      ) : states.isError ? (
        <p className="px-4 py-3 text-sm text-destructive">Failed to load the status: {states.error.detail()}</p>
      ) : (
        <div className="h-28 animate-pulse bg-muted/20" />
      )}
    </Card>
  );
}

function ModelStateRow({ state }: { state: ModelState }) {
  const problem = modelProblem(state);
  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-sm font-medium">{MODEL_USE[state.kind]}</p>
        <Badge variant={problem ? "warning" : "success"}>{problem ? "Needs attention" : "Working"}</Badge>
      </div>
      {problem && <p className="mt-1 text-sm" role="alert">{problem}</p>}
      {state.no_residency && (
        <p className="mt-1 text-sm">
          {NO_RESIDENCY} To stop using it, set <code>cloud_decision_model</code> to <code>off</code>.
        </p>
      )}
      <p className="mt-0.5 break-words text-xs text-muted-foreground">
        {state.model} · Last request {formatRelative(state.last_request_at)}
        {problem && state.failing_since && <> · Failing since {new Date(state.failing_since).toLocaleString()}</>}
      </p>
    </li>
  );
}
