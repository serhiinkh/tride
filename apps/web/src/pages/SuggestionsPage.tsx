import { useNavigate, useParams } from "react-router-dom";

import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { SuggestedUpdatesPanel } from "@/components/files/SuggestedUpdatesPanel";
import { useFiles } from "@/hooks/useFiles";

/** Every suggested change of a project. A suggestion has its own address, so it can be linked. */
export function SuggestionsPage() {
  const { projectId, suggestionId } = useParams<{ projectId: string; suggestionId: string }>();
  const files = useFiles(projectId);
  const navigate = useNavigate();
  if (!projectId) return null;

  const base = `/projects/${projectId}/suggestions`;
  return (
    <PageContainer>
      <section className="flex flex-col gap-4">
        <PageHeader
          title="Suggestions"
          description="Changes that people and agents propose. A file changes only when you apply one."
        />
        <SuggestedUpdatesPanel
          projectId={projectId}
          files={files.data ?? []}
          selectedId={suggestionId ?? null}
          onSelect={(id) => void navigate(id ? `${base}/${id}` : base, { replace: true })}
        />
      </section>
    </PageContainer>
  );
}
