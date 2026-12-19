import { ArrowUpRight, FilePlus2 } from "lucide-react";
import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

/** Welcome content shared by the draft and an explicitly created empty chat. */
export function ChatEmptyState({ projectId }: { projectId: string }) {
  return (
    <div className="@container flex min-h-0 flex-1 overflow-y-auto px-6 py-8">
      <section
        aria-labelledby="chat-welcome-title"
        className="m-auto grid w-full max-w-4xl items-center gap-8 @2xl:grid-cols-[1.2fr_1fr] @2xl:gap-12"
      >
        <div className="flex flex-col gap-5">
          <p className="text-sm font-medium text-muted-foreground">A space to think with your sources</p>
          <h1
            id="chat-welcome-title"
            className="text-balance text-3xl font-semibold leading-[1.1] tracking-tight @2xl:text-5xl"
          >
            Your knowledge.<br />
            <span className="text-muted-foreground">A conversation away.</span>
          </h1>
          <p className="max-w-sm text-pretty text-sm leading-relaxed text-muted-foreground">
            Explore your project's files, connect ideas, and find answers
            with sources you can follow. Start with a question below.
          </p>
        </div>
        <Card>
          <CardHeader className="gap-3 space-y-0 p-6">
            <div className="mb-1 flex size-10 items-center justify-center rounded-xl bg-muted text-muted-foreground">
              <FilePlus2 className="size-5" aria-hidden="true" />
            </div>
            <CardTitle><h2>Give your chat some context</h2></CardTitle>
            <CardDescription className="leading-relaxed">
              Add documents to build your project's knowledge. Upload files
              or connect a source from Data.
            </CardDescription>
          </CardHeader>
          <CardFooter className="px-6 pb-6 pt-0">
            <Button variant="outline" asChild>
              <Link to={`/projects/${projectId}/files`}>
                Add files
                <ArrowUpRight data-icon="inline-end" aria-hidden="true" />
              </Link>
            </Button>
          </CardFooter>
        </Card>
      </section>
    </div>
  );
}
