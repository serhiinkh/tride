import type { Ctx } from "@milkdown/kit/ctx";
import { commandsCtx } from "@milkdown/kit/core";
import {
  clearTextInCurrentBlockCommand,
  codeBlockSchema,
  setBlockTypeCommand,
} from "@milkdown/kit/preset/commonmark";
import type { Node } from "@milkdown/kit/prose/model";
import { Plugin, TextSelection } from "@milkdown/kit/prose/state";
import { Decoration, DecorationSet, type EditorView, type NodeView } from "@milkdown/kit/prose/view";
import { $prose, $view } from "@milkdown/kit/utils";

import { renderDiagram } from "@/lib/diagram";

const RENDER_DELAY_MS = 300;
let nextId = 0;

const isMermaid = (node: Node) => String(node.attrs.language).toLowerCase() === "mermaid";

/** Shows a `mermaid` code block as a diagram, and its source while the cursor is in it. */
class MermaidView implements NodeView {
  readonly dom = document.createElement("div");
  readonly contentDOM = document.createElement("code");
  private readonly diagram = document.createElement("div");
  private readonly message = document.createElement("p");
  private readonly id = `diagram-${nextId++}`;
  private readonly theme = new MutationObserver(() => void this.render());
  private timer: number | undefined;
  private renders = 0;

  constructor(
    private node: Node,
    private readonly view: EditorView,
    private readonly getPos: () => number | undefined,
  ) {
    this.dom.className = "mermaid-block";
    const source = document.createElement("pre");
    source.append(this.contentDOM);
    this.diagram.className = "mermaid-diagram";
    this.diagram.contentEditable = "false";
    this.diagram.title = "Click to edit";
    this.diagram.addEventListener("mousedown", this.edit);
    this.message.className = "mermaid-message";
    this.message.contentEditable = "false";
    this.message.setAttribute("role", "status");
    this.dom.append(source, this.diagram, this.message);
    this.theme.observe(document.documentElement, { attributeFilter: ["class"] });
    void this.render();
  }

  update(node: Node): boolean {
    if (node.type !== this.node.type || !isMermaid(node)) return false;
    const changed = node.textContent !== this.node.textContent;
    this.node = node;
    if (changed) {
      window.clearTimeout(this.timer);
      this.timer = window.setTimeout(() => void this.render(), RENDER_DELAY_MS);
    }
    return true;
  }

  // Only the source text belongs to the document.
  ignoreMutation(mutation: { type: string; target: globalThis.Node }): boolean {
    return mutation.type !== "selection" && !this.contentDOM.contains(mutation.target);
  }

  destroy(): void {
    this.renders++;
    window.clearTimeout(this.timer);
    this.theme.disconnect();
  }

  private readonly edit = (event: MouseEvent) => {
    const position = this.getPos();
    if (event.button !== 0 || position === undefined) return;
    event.preventDefault();
    const { state } = this.view;
    this.view.dispatch(
      state.tr.setSelection(TextSelection.create(state.doc, position + 1)),
    );
    this.view.focus();
  };

  private async render(): Promise<void> {
    const current = ++this.renders;
    const source = this.node.textContent;
    const dark = document.documentElement.classList.contains("dark");
    const diagram = source.trim() ? await renderDiagram(this.id, source, dark) : null;
    if (current !== this.renders) return;
    let image: HTMLImageElement | undefined;
    if (diagram) {
      image = new Image(diagram.width, diagram.height);
      image.alt = "Diagram";
      image.draggable = false;
      image.src = diagram.src;
    }
    this.dom.classList.toggle("has-diagram", image !== undefined);
    this.diagram.replaceChildren(...(image ? [image] : []));
    this.message.textContent =
      image || !source.trim() ? "" : "This diagram cannot be drawn. Check its text.";
  }
}

export const mermaidView = $view(codeBlockSchema.node, () => (node, view, getPos) => {
  if (isMermaid(node)) return new MermaidView(node, view, getPos);
  // Other code blocks keep the look their schema gives them.
  const { dom, contentDOM } = renderCodeBlock(node);
  return {
    dom,
    contentDOM,
    update: (next) => next.type === node.type && next.attrs.language === node.attrs.language,
  };
});

function renderCodeBlock(node: Node) {
  const dom = document.createElement("pre");
  const contentDOM = document.createElement("code");
  if (node.attrs.language) dom.dataset.language = node.attrs.language;
  dom.append(contentDOM);
  return { dom, contentDOM };
}

/** Marks the code block that holds the cursor, so its source can be shown. */
export const mermaidEditing = $prose(
  () =>
    new Plugin({
      props: {
        decorations: ({ doc, selection }) => {
          const { $from, $to } = selection;
          if (!$from.sameParent($to) || !$from.parent.type.spec.code) return null;
          return DecorationSet.create(doc, [
            Decoration.node($from.before(), $from.after(), { class: "is-editing" }),
          ]);
        },
      },
    }),
);

export function insertDiagram(ctx: Ctx): void {
  const commands = ctx.get(commandsCtx);
  commands.call(clearTextInCurrentBlockCommand.key);
  commands.call(setBlockTypeCommand.key, {
    nodeType: codeBlockSchema.type(ctx),
    attrs: { language: "mermaid" },
  });
}
