/** As Jira writes a key. Not a part of an address, a branch or a longer name. Keep in step with
 *  `_TICKET_KEY` in the engine's jira_source_service.py. */
const TICKET_KEY = /(?<![\w/-])[A-Z][A-Z0-9_]+-\d+(?![\w-])/g;

/** How many keys one request asks for. */
export const MAX_TICKET_KEYS = 100;

/** What looks like a key, each one once. The last ones win, because they are the newest messages. */
export function ticketKeys(texts: readonly string[]): string[] {
  const found = new Set(texts.flatMap((text) => text.match(TICKET_KEY) ?? []));
  return [...found].slice(-MAX_TICKET_KEYS).sort();
}

type HastNode = {
  type: string;
  tagName?: string;
  value?: string;
  properties?: Record<string, unknown>;
  children?: HastNode[];
};

/** Marks a link that Tride added. Text cannot, because Markdown sets no such attribute. */
export const TICKET_LINK = "dataTicket";

/** Rehype plugin: turn the keys of known tickets into links, except in code and in other links.
 *  `links` holds the address of each key. */
export function linkTickets(links: ReadonlyMap<string, string>) {
  const visit = (node: HastNode): HastNode[] => {
    if (node.type === "text") {
      const text = node.value ?? "";
      const out: HastNode[] = [];
      let last = 0;
      for (const match of text.matchAll(TICKET_KEY)) {
        const href = links.get(match[0]);
        if (!href) continue;
        if (match.index > last) out.push({ type: "text", value: text.slice(last, match.index) });
        out.push({
          type: "element",
          tagName: "a",
          properties: { href, [TICKET_LINK]: "true" },
          children: [{ type: "text", value: match[0] }],
        });
        last = match.index + match[0].length;
      }
      if (last === 0) return [node];
      if (last < text.length) out.push({ type: "text", value: text.slice(last) });
      return out;
    }
    if (node.children && !["a", "code", "pre"].includes(node.tagName ?? "")) {
      node.children = node.children.flatMap(visit);
    }
    return [node];
  };
  return (tree: HastNode) => {
    if (links.size > 0) visit(tree);
  };
}
