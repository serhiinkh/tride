import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useModelChoices, useSaveModelChoice } from "@/hooks/useModelChoices";
import type { RoleChoice } from "@/lib/api";
import { choiceProblem, optionName, otherOptions, SERVER } from "@/lib/modelChoices";

const roles = {
  base: { title: "Answer model", description: "Writes answers and summaries." },
  decision: { title: "Decision model", description: "Checks citations and sorts documents with short questions." },
};

/** Choosing the models for everybody. Hidden when the server settings decide alone. */
export function ModelChoices() {
  const { data } = useModelChoices();
  const choices = data?.filter((choice) => choice.chosen !== null || choice.options.some((option) => option.provider));
  if (!choices?.length) return null;
  return (
    <Card className="overflow-hidden p-0">
      <div className="border-b px-4 py-3">
        <h3 className="text-sm font-semibold">Choose models</h3>
        <p className="mt-0.5 text-xs text-muted-foreground">
          For everybody, without a restart. Questions and document text are sent to the provider of the model.
        </p>
      </div>
      <div className="divide-y">{choices.map((choice) => <Choice key={choice.role} choice={choice} />)}</div>
    </Card>
  );
}

function Choice({ choice }: { choice: RoleChoice }) {
  const save = useSaveModelChoice();
  const { title, description } = roles[choice.role];
  const problem = choiceProblem(choice);
  const isListed = choice.options.some((option) => option.value === choice.chosen);
  const change = (value: string) =>
    save.mutate({ role: choice.role, model: value === SERVER ? null : value }, {
      onSuccess: () => toast.success(`${title} changed`),
      onError: (error) => toast.error("Could not change the model", { description: error.detail() }),
    });
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
      <div className="min-w-0 flex-1 basis-52">
        <p className="text-sm font-medium">{title}</p>
        <p className="mt-0.5 text-xs text-muted-foreground" role={save.isPending ? "status" : undefined}>
          {save.isPending ? "Checking if the model answers…" : description}
        </p>
        {problem && <p className="mt-1 break-words text-xs text-destructive">{problem}</p>}
      </div>
      <Select value={choice.chosen ?? SERVER} onValueChange={change} disabled={save.isPending}>
        <SelectTrigger aria-label={title} className="w-full sm:w-96 [&>span]:block [&>span]:min-w-0"><SelectValue /></SelectTrigger>
        <SelectContent><SelectGroup>
          <SelectItem value={SERVER}>
            <span className="flex min-w-0 items-center gap-2">
              <span className="truncate">{optionName(choice.server_setting)}</span>
              <Badge variant="outline" className="shrink-0 whitespace-nowrap">Server default</Badge>
            </span>
          </SelectItem>
          {otherOptions(choice).map((option) => <SelectItem key={option.value} value={option.value}>{optionName(option)}</SelectItem>)}
          {choice.chosen && !isListed && <SelectItem value={choice.chosen} disabled>{choice.chosen}</SelectItem>}
        </SelectGroup></SelectContent>
      </Select>
    </div>
  );
}
