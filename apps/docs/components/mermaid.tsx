import { renderMermaidSVG } from 'beautiful-mermaid';

// Diagrams come from repository-owned MDX, never from uploaded project documents.
export function Mermaid({ chart }: { chart: string }) {
  const svg = renderMermaidSVG(chart, {
    bg: 'var(--color-fd-background)',
    fg: 'var(--color-fd-foreground)',
    transparent: true,
  });
  return (
    <div
      className="mermaid-diagram my-6 overflow-x-auto rounded-lg border p-4"
      role="img"
      aria-label="Architecture diagram"
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}
