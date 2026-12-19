import { useParams } from "react-router-dom";

import { ChatView } from "@/pages/ChatView";

/**
 * Two-panel chat surface: the active chat (or empty state) plus an optional
 * citation panel rendered by ChatView. Project chat history lives in the
 * global sidebar; the title dropdown retains rename/delete controls.
 *
 * `h-full` works because AppShell's main is already height-constrained to
 * the viewport (no padding around it any more).
 */
export function ProjectChatTab() {
  const { projectId } = useParams<{ projectId: string }>();

  return (
    <div className="flex h-full overflow-hidden">
      <ChatView key={projectId} />
    </div>
  );
}
