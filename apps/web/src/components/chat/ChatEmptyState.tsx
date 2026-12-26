import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useProjectBrief } from "@/hooks/useProjectBrief";
import { useProject } from "@/hooks/useProjects";
import type { ProjectBrief } from "@/lib/api";

const DEFAULT_INTRO =
  "Explore your project's files, connect ideas, and find answers with sources you can follow. Start with a question below.";

type Props = {
  projectId: string;
  /** Sends a suggested question as the first message. */
  onAsk: (question: string) => void;
  disabled?: boolean;
};

/** Welcome content shared by the draft and an explicitly created empty chat. */
export function ChatEmptyState({ projectId, onAsk, disabled = false }: Props) {
  const brief = useProjectBrief(projectId);
  const project = useProject(projectId);
  const data = brief.data;
  const overview = data?.status === "ready" ? data.overview : null;

  // Wait for the brief, so the project name does not flash before the title.
  const title = brief.isLoading ? null : (data?.title ?? project.data?.name);

  return (
    <div className="@container flex min-h-0 flex-1 overflow-y-auto px-6 py-8">
      <section
        aria-label="New chat"
        className="m-auto grid w-full max-w-4xl items-center gap-8 @2xl:grid-cols-[1.2fr_1fr] @2xl:gap-12"
      >
        <div className="flex flex-col gap-4">
          {title ? (
            <h1 className="text-balance break-words text-2xl font-semibold leading-tight tracking-tight">{title}</h1>
          ) : (
            <div aria-hidden="true" className="h-[1.875rem] w-3/4 animate-pulse rounded-md bg-muted/40" />
          )}
          <p className="max-w-md text-pretty text-sm leading-relaxed text-muted-foreground">
            {overview ?? DEFAULT_INTRO}
          </p>
          {data && data.file_count > 0 && <ProjectStats brief={data} />}
        </div>
        <SideCard
          projectId={projectId}
          brief={data}
          isLoading={brief.isLoading}
          onAsk={onAsk}
          disabled={disabled}
        />
      </section>
    </div>
  );
}

function ProjectStats({ brief }: { brief: ProjectBrief }) {
  const files = `${brief.file_count} ${brief.file_count === 1 ? "file" : "files"}`;
  return (
    <ul aria-label="Project contents" className="flex flex-wrap gap-1.5">
      <li>
        <Badge variant="secondary">{files}</Badge>
      </li>
      {brief.labels.map((item) => (
        <li key={item.label}>
          <Badge variant="outline" className="font-normal">
            {item.label} <span className="ml-1 text-muted-foreground">{item.count}</span>
          </Badge>
        </li>
      ))}
    </ul>
  );
}

function SideCard({
  projectId,
  brief,
  isLoading,
  onAsk,
  disabled,
}: {
  projectId: string;
  brief: ProjectBrief | undefined;
  isLoading: boolean;
  onAsk: (question: string) => void;
  disabled: boolean;
}) {
  if (isLoading) {
    return (
      <Card aria-busy="true">
        <CardHeader className="gap-3 space-y-0 p-6">
          <CardTitle><h2>Try asking</h2></CardTitle>
          <CardDescription>Reading your project.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-2 px-6 pb-6 pt-0">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-10 animate-pulse rounded-md bg-muted/40" />
          ))}
        </CardContent>
      </Card>
    );
  }

  if (!brief || brief.status === "empty") {
    return (
      <Card>
        <CardHeader className="gap-3 space-y-0 p-6">
          <CardTitle><h2>Give your chat some context</h2></CardTitle>
          <CardDescription className="leading-relaxed">
            Add documents to build your project's knowledge. Upload files
            or connect a source from Data.
          </CardDescription>
        </CardHeader>
        <CardFooter className="px-6 pb-6 pt-0">
          <Button variant="outline" asChild>
            <Link to={`/projects/${projectId}/files`}>Add files</Link>
          </Button>
        </CardFooter>
      </Card>
    );
  }

  if (brief.status === "pending") {
    return (
      <Card>
        <CardHeader className="gap-3 space-y-0 p-6">
          <CardTitle><h2>Reading your files</h2></CardTitle>
          <CardDescription className="leading-relaxed">
            Suggested questions appear here once processing finishes. You can
            already ask about anything below.
          </CardDescription>
        </CardHeader>
      </Card>
    );
  }

  if (brief.status === "unavailable" || brief.questions.length === 0) {
    return (
      <Card>
        <CardHeader className="gap-3 space-y-0 p-6">
          <CardTitle><h2>Ask about your files</h2></CardTitle>
          <CardDescription className="leading-relaxed">
            Type a question below. Answers cite the sections they come from.
          </CardDescription>
        </CardHeader>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="gap-3 space-y-0 p-6">
        <CardTitle><h2>Try asking</h2></CardTitle>
        <CardDescription>
          Based on {brief.ready_file_count}{" "}
          {brief.ready_file_count === 1 ? "file" : "files"} in this project.
        </CardDescription>
      </CardHeader>
      <CardContent className="px-6 pb-6 pt-0">
        <ul className="flex flex-col gap-2">
          {brief.questions.map((question) => (
            <li key={question}>
              <Button
                variant="outline"
                className="h-auto w-full justify-start whitespace-normal py-2.5 text-left font-normal leading-snug"
                disabled={disabled}
                onClick={() => onAsk(question)}
              >
                {question}
              </Button>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
