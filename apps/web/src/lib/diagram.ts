/** Draw Mermaid text. Returns null when the text is not a valid diagram.
 *
 *  The result is an SVG inside an image, which browsers isolate: scripts, links and
 *  outside content in it do nothing. Agents write these diagrams, so do not insert
 *  the SVG into the page instead. */
export async function renderDiagram(
  id: string,
  source: string,
  dark: boolean,
): Promise<HTMLImageElement | null> {
  try {
    // lazy: large, and most files have no diagram.
    const { default: mermaid } = await import("mermaid");
    const { svg, width, height } = await mermaid.render(id, source, {
      config: { theme: dark ? "dark" : "neutral" },
    });
    const image = new Image(Math.ceil(width), Math.ceil(height));
    image.alt = "Diagram";
    image.draggable = false;
    image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    await image.decode();
    return image;
  } catch {
    return null;
  }
}
