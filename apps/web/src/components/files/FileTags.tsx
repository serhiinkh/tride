import { useId, useState } from "react";

import { LabelChip } from "@/components/files/LabelChip";
import { Button } from "@/components/ui/button";

const VISIBLE_TAGS = 2;

export function FileTags({
  tags,
  summary,
  showAll = false,
}: {
  tags: string[];
  summary?: string | null;
  /** Where there is room for every tag. */
  showAll?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const id = useId();
  if (tags.length === 0) return null;

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-1" aria-label="File tags"
      onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
      <div id={id} className="contents">
        {(showAll || expanded ? tags : tags.slice(0, VISIBLE_TAGS)).map((tag) => (
          <LabelChip key={tag} label={tag} summary={summary} />
        ))}
      </div>
      {!showAll && tags.length > VISIBLE_TAGS && (
        <Button type="button" variant="ghost" size="sm" className="h-6 px-1.5"
          aria-expanded={expanded} aria-controls={id}
          onClick={() => setExpanded((value) => !value)}>
          {expanded ? "Show fewer" : `+${tags.length - VISIBLE_TAGS} more`}
        </Button>
      )}
    </div>
  );
}
