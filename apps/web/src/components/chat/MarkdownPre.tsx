import { useQuery } from "@tanstack/react-query";
import { type ComponentProps, isValidElement, useEffect, useId, useState } from "react";
import type { ExtraProps } from "react-markdown";

import { useTheme } from "@/components/ThemeProvider";
import { renderDiagram } from "@/lib/diagram";

const REDRAW_DELAY_MS = 300;

/** A code block in an answer. Mermaid blocks are drawn as diagrams.
 *
 *  Pass this component to react-markdown as it is. An inline wrapper would be a new
 *  component on every render, and the diagram would flash while an answer streams. */
export function MarkdownPre({ node: _node, children, ...props }: ComponentProps<"pre"> & ExtraProps) {
  const block = <pre {...props}>{children}</pre>;
  if (!isValidElement<{ className?: string; children?: unknown }>(children)) return block;
  const { className, children: source } = children.props;
  if (!/(^|\s)language-mermaid(\s|$)/i.test(className ?? "")) return block;
  return <AnswerDiagram source={String(source ?? "")}>{block}</AnswerDiagram>;
}

/** Shows the source until the diagram can be drawn, so nothing is ever hidden. */
function AnswerDiagram({ source, children }: { source: string; children: React.ReactNode }) {
  const id = `answer-diagram-${useId().replace(/[^\w-]/g, "")}`;
  const isDark = useTheme().resolvedTheme === "dark";
  const [showText, setShowText] = useState(false);
  // An answer grows word by word. Draw when it pauses, not on every word.
  const [settled, setSettled] = useState(source);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(source), REDRAW_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [source]);
  const { data: diagram } = useQuery({
    queryKey: ["diagram", settled, isDark],
    queryFn: () => renderDiagram(id, settled, isDark),
    staleTime: Infinity,
    retry: false,
  });

  if (!diagram || settled !== source) return children;
  return (
    <div className="not-prose my-3">
      {showText ? (
        <div className="prose max-w-none">{children}</div>
      ) : (
        <div className="scrollbar-thin overflow-x-auto rounded-md border bg-card p-4">
          <img
            src={diagram.src}
            width={diagram.width}
            height={diagram.height}
            alt="Diagram"
            className="mx-auto block h-auto max-w-full"
          />
        </div>
      )}
      <button
        type="button"
        onClick={() => setShowText((shown) => !shown)}
        className="mt-1 text-xs text-muted-foreground hover:text-foreground"
      >
        {showText ? "Show diagram" : "Show text"}
      </button>
    </div>
  );
}
