import { MessageSquarePlus } from "lucide-react";
import { toast } from "sonner";

import { RailTooltip } from "@/components/AppSidebar/RailTooltip";
import { Button } from "@/components/ui/button";
import { useCreateChat } from "@/hooks/useChats";
import { cn } from "@/lib/utils";

export function NewChatButton({ projectId, collapsed = false }: { projectId: string; collapsed?: boolean }) {
  const createChat = useCreateChat(projectId);
  const button = (
    <Button
      variant="ghost"
      size="icon"
      className={cn("shrink-0", collapsed ? "size-8 text-muted-foreground" : "size-7")}
      aria-label="New project chat"
      title={collapsed ? undefined : "New chat"}
      disabled={createChat.isPending}
      onClick={() => createChat.mutate(undefined, {
        onError: (error) => toast.error("Couldn't start chat", { description: error.message }),
      })}
    >
      <MessageSquarePlus aria-hidden="true" />
    </Button>
  );
  return collapsed ? <RailTooltip label="New chat">{button}</RailTooltip> : button;
}
