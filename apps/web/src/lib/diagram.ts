export type Diagram = { src: string; width: number; height: number };

/** Draw Mermaid text. Returns null when the text is not a valid diagram.
 *
 *  Show `src` only in an `<img>`. Browsers isolate an SVG there: scripts, links and
 *  outside content in it do nothing. Agents and models write these diagrams, so do
 *  not insert the SVG into the page instead. */
export async function renderDiagram(
  id: string,
  source: string,
  dark: boolean,
): Promise<Diagram | null> {
  try {
    // lazy: large, and most pages have no diagram.
    const { default: mermaid } = await import("mermaid");
    const { svg, width, height } = await mermaid.render(id, source, {
      config: { theme: dark ? "dark" : "neutral" },
    });
    const src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    const probe = new Image();
    probe.src = src;
    await probe.decode();
    return { src, width: Math.ceil(width), height: Math.ceil(height) };
  } catch {
    return null;
  }
}
