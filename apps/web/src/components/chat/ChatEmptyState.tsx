import { MessageSquare, Plus } from "lucide-react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useCreateChat } from "@/hooks/useChats";

export function ChatEmptyState() {
  const { projectId } = useParams<{ projectId: string }>();
  const createChat = useCreateChat(projectId!);

  const onStart = () =>
    createChat.mutate(undefined, {
      onError: (err) =>
        toast.error("Could not start chat", { description: err.message }),
    });

  return (
    <div className="flex flex-1 items-center justify-center p-6">
      <Card className="flex max-w-md flex-col items-center gap-3 p-12 text-center">
        <div className="flex h-12 w-12 items-center justify-center rounded-full bg-primary/10 text-primary">
          <MessageSquare className="h-6 w-6" />
        </div>
        <div>
          <h3 className="text-base font-semibold">Start a conversation</h3>
          <p className="mt-1 text-sm text-muted-foreground">
            Ask questions grounded in this project's files. Each chat is private
            to you.
          </p>
        </div>
        <Button
          onClick={onStart}
          disabled={createChat.isPending}
          className="mt-2"
        >
          <Plus className="mr-1.5 h-4 w-4" />
          {createChat.isPending ? "Creating…" : "New chat"}
        </Button>
      </Card>
    </div>
  );
}
