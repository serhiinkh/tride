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

import { splitFrontMatter } from "@/lib/frontMatter";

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
  const read = useRef(() => initialMarkdown);
  const callbacks = useRef({ onChange, onError });
  callbacks.current = { onChange, onError };

  useImperativeHandle(ref, () => ({ read: () => read.current() }), []);

  useEffect(() => {
    let closed = false;
    const editor = new CrepeBuilder({
      root: root.current,
      defaultValue: body,
      preserveSource: true,
      ariaLabel: label,
    });
    editor
      .addFeature(blockEdit)
      .addFeature(cursor)
      .addFeature(linkTooltip)
      .addFeature(listItem)
      .addFeature(placeholder, { text: "Write something, or type / for options" })
      .addFeature(table)
      .addFeature(toolbar);
    editor.editor.use(imageAsText);
    // It saves empty lines as `<br />`.
    void editor.editor.remove(remarkPreserveEmptyLinePlugin);
    editor.on((listener) =>
      listener.markdownUpdated((_ctx, markdown) => {
        if (!closed) callbacks.current.onChange(frontMatter + markdown);
      }),
    );
    const created = editor.create().then(
      () => {
        if (!closed) read.current = () => frontMatter + editor.getMarkdown();
      },
      () => {
        if (!closed) callbacks.current.onError();
      },
    );
    return () => {
      closed = true;
      void created.then(() => editor.destroy());
    };
  }, [body, frontMatter, label]);

  return (
    <div className="markdown-editor rounded-md border bg-card shadow-xs focus-within:border-muted-foreground/50">
      {frontMatter && (
        <div className="border-b px-4 py-3 text-xs text-muted-foreground">
          <pre className="overflow-x-auto font-mono">{frontMatter.trim()}</pre>
          <p className="mt-2">Switch to Markdown to edit these settings.</p>
        </div>
      )}
      <div ref={root} />
    </div>
  );
}
