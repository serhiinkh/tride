import { CrepeBuilder } from "@milkdown/crepe/builder";
import { blockEdit } from "@milkdown/crepe/feature/block-edit";
import { cursor } from "@milkdown/crepe/feature/cursor";
import { linkTooltip } from "@milkdown/crepe/feature/link-tooltip";
import { listItem } from "@milkdown/crepe/feature/list-item";
import { placeholder } from "@milkdown/crepe/feature/placeholder";
import { table } from "@milkdown/crepe/feature/table";
import { toolbar } from "@milkdown/crepe/feature/toolbar";
import { imageSchema, remarkPreserveEmptyLinePlugin } from "@milkdown/kit/preset/commonmark";
import { type Ref, useEffect, useImperativeHandle, useRef, useState } from "react";

import { insertDiagram, mermaidEditing, mermaidView } from "@/components/files/mermaidBlock";
import { readSettings, splitFrontMatter, writeSettings } from "@/lib/frontMatter";

import "./MarkdownEditor.css";

export type MarkdownEditorHandle = {
  /** The text as it is now. `onChange` lags a moment behind typing. */
  read: () => string;
};

type Props = {
  ref: Ref<MarkdownEditorHandle>;
  /** Read once. Remount with a new `key` to load other text. */
  initialMarkdown: string;
  label: string;
  onChange: (markdown: string) => void;
  onError: () => void;
};

// Never load images from file text. Agents write these files, so an image URL
// could smuggle data out as soon as somebody opens one.
const imageAsText = imageSchema.extendSchema((base) => (ctx) => {
  const schema = base(ctx);
  return {
    ...schema,
    parseDOM: [
      {
        tag: "span[data-image-src]",
        getAttrs: (dom) => ({
          src: dom.dataset.imageSrc ?? "",
          alt: dom.dataset.imageAlt ?? "",
          title: dom.dataset.imageTitle ?? "",
        }),
      },
      ...(schema.parseDOM ?? []),
    ],
    toDOM: (node) => [
      "span",
      {
        "data-image-src": node.attrs.src,
        "data-image-alt": node.attrs.alt,
        "data-image-title": node.attrs.title,
      },
      `[image: ${node.attrs.alt || node.attrs.src}]`,
    ],
  };
});

/** Formatted Markdown editor. Only the blocks that were edited are written again,
 *  everything else keeps its original text. */
export default function MarkdownEditor({
  ref,
  initialMarkdown,
  label,
  onChange,
  onError,
}: Props) {
  const root = useRef<HTMLDivElement>(null);
  const [[frontMatter, body]] = useState(() => splitFrontMatter(initialMarkdown));
  const [settings, setSettings] = useState(() => readSettings(frontMatter));
  const currentFrontMatter = useRef(frontMatter);
  const readBody = useRef(() => body);
  const read = () => currentFrontMatter.current + readBody.current();
  const callbacks = useRef({ onChange, onError });
  callbacks.current = { onChange, onError };

  useImperativeHandle(ref, () => ({ read }), []);

  const editSettings = (value: string) => {
    setSettings(value);
    currentFrontMatter.current = writeSettings(frontMatter, value);
    onChange(read());
  };

  useEffect(() => {
    let closed = false;
    const editor = new CrepeBuilder({
      root: root.current,
      defaultValue: body,
      preserveSource: true,
      ariaLabel: label,
    });
    editor
      .addFeature(blockEdit, {
        buildMenu: (menu) =>
          menu
            .getGroup("advanced")
            .addItem("diagram", { label: "Diagram", icon: "", onRun: insertDiagram }),
      })
      .addFeature(cursor)
      .addFeature(linkTooltip)
      .addFeature(listItem)
      .addFeature(placeholder, { text: "Write something, or type / for options" })
      .addFeature(table)
      .addFeature(toolbar);
    editor.editor.use(imageAsText).use(mermaidView).use(mermaidEditing);
    // It saves empty lines as `<br />`.
    void editor.editor.remove(remarkPreserveEmptyLinePlugin);
    editor.on((listener) =>
      listener.markdownUpdated((_ctx, markdown) => {
        if (!closed) callbacks.current.onChange(currentFrontMatter.current + markdown);
      }),
    );
    const created = editor.create().then(
      () => {
        if (!closed) readBody.current = () => editor.getMarkdown();
      },
      () => {
        if (!closed) callbacks.current.onError();
      },
    );
    return () => {
      closed = true;
      void created.then(() => editor.destroy());
    };
  }, [body, label]);

  return (
    <div className="markdown-editor rounded-md border bg-card shadow-xs focus-within:border-muted-foreground/50">
      {frontMatter && (
        <div className="border-b px-4 py-3 font-mono text-xs leading-5 text-muted-foreground">
          <div aria-hidden>---</div>
          <textarea
            value={settings}
            onChange={(event) => editSettings(event.target.value)}
            rows={settings.split("\n").length}
            wrap="off"
            spellCheck={false}
            aria-label="File settings"
            className="scrollbar-thin block w-full resize-none overflow-y-hidden bg-transparent text-foreground outline-hidden"
          />
          <div aria-hidden>---</div>
        </div>
      )}
      <div ref={root} />
    </div>
  );
}
