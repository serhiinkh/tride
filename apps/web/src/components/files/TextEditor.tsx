import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import { markdown, markdownLanguage } from "@codemirror/lang-markdown";
import { yamlFrontmatter } from "@codemirror/lang-yaml";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { highlightSelectionMatches, search, searchKeymap } from "@codemirror/search";
import { EditorSelection } from "@codemirror/state";
import { type Command, EditorView, keymap } from "@codemirror/view";
import { tags } from "@lezer/highlight";
import { useEffect, useRef, useState } from "react";

export type TextEditorProps = {
  /** Read once. Remount with a new `key` to load other text. */
  initialText: string;
  label: string;
  isMarkdown: boolean;
  onChange: (text: string) => void;
};

/** Raw text editor. Adds Markdown highlighting and shortcuts for Markdown files. */
export default function TextEditor({
  initialText,
  label,
  isMarkdown,
  onChange,
}: TextEditorProps) {
  const root = useRef<HTMLDivElement>(null);
  const [text] = useState(initialText);
  const changed = useRef(onChange);
  changed.current = onChange;

  useEffect(() => {
    const view = new EditorView({
      parent: root.current!,
      doc: text,
      extensions: [
        history(),
        search({ top: true }),
        highlightSelectionMatches(),
        EditorView.lineWrapping,
        EditorView.contentAttributes.of({ "aria-label": label }),
        EditorView.updateListener.of((update) => {
          if (update.docChanged) changed.current(update.state.doc.toString());
        }),
        isMarkdown
          ? [
              yamlFrontmatter({ content: markdown({ base: markdownLanguage }) }),
              keymap.of([
                { key: "Mod-b", run: toggleMark("**") },
                { key: "Mod-i", run: toggleMark("*") },
              ]),
              syntaxHighlighting(highlighting),
            ]
          : [],
        keymap.of([...searchKeymap, ...historyKeymap, ...defaultKeymap]),
        theme,
      ],
    });
    return () => view.destroy();
  }, [text, label, isMarkdown]);

  return (
    <div
      ref={root}
      className="rounded-md border bg-card shadow-xs focus-within:border-muted-foreground/50"
    />
  );
}

/** Wrap the selection in a mark such as `**`, or remove it when it is there. */
function toggleMark(mark: string): Command {
  return (view) => {
    const { state } = view;
    const size = mark.length;
    view.dispatch(
      state.changeByRange(({ from, to }) => {
        const marked =
          state.sliceDoc(from - size, from) === mark &&
          state.sliceDoc(to, to + size) === mark &&
          // Inside `**bold**`, a single `*` is part of the bold mark.
          (size > 1 || isItalic(state.sliceDoc(Math.max(0, from - 3), from)));
        return marked
          ? {
              changes: [
                { from: from - size, to: from },
                { from: to, to: to + size },
              ],
              range: EditorSelection.range(from - size, to - size),
            }
          : {
              changes: [
                { from, insert: mark },
                { from: to, insert: mark },
              ],
              range: EditorSelection.range(from + size, to + size),
            };
      }),
      { userEvent: "input", scrollIntoView: true },
    );
    return true;
  };
}

function isItalic(before: string): boolean {
  return (/\*+$/.exec(before)?.[0].length ?? 0) % 2 === 1;
}

const muted = "hsl(var(--muted-foreground))";

const highlighting = HighlightStyle.define([
  { tag: tags.heading1, fontWeight: "700", fontSize: "1.3em" },
  { tag: tags.heading2, fontWeight: "700", fontSize: "1.15em" },
  { tag: tags.heading, fontWeight: "700" },
  { tag: tags.strong, fontWeight: "700" },
  { tag: tags.emphasis, fontStyle: "italic" },
  { tag: tags.strikethrough, textDecoration: "line-through" },
  { tag: tags.link, textDecoration: "underline", textUnderlineOffset: "3px" },
  { tag: tags.monospace, backgroundColor: "hsl(var(--muted))", borderRadius: "3px" },
  { tag: [tags.quote, tags.comment], color: muted },
  {
    tag: [tags.processingInstruction, tags.contentSeparator, tags.url, tags.labelName, tags.meta],
    color: muted,
    fontWeight: "400",
  },
  { tag: [tags.definition(tags.propertyName), tags.propertyName], color: muted },
]);

const theme = EditorView.theme({
  "&": { color: "hsl(var(--foreground))", fontSize: "14px" },
  "&.cm-focused": { outline: "none" },
  ".cm-scroller": {
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
    lineHeight: "1.7",
  },
  // The side margins match the formatted view, so the text does not jump sideways.
  ".cm-content": {
    minHeight: "24rem",
    padding: "1.5rem 0 3rem",
    caretColor: "hsl(var(--foreground))",
  },
  ".cm-line": { padding: "0 2rem 0 5rem" },
  "@media (max-width: 720px)": { ".cm-line": { padding: "0 1rem" } },
  ".cm-selectionMatch": { backgroundColor: "hsl(var(--primary) / 0.12)" },
  ".cm-searchMatch": { backgroundColor: "hsl(var(--warning) / 0.3)" },
  ".cm-searchMatch-selected": { backgroundColor: "hsl(var(--warning) / 0.6)" },
  ".cm-panels": {
    backgroundColor: "hsl(var(--card))",
    color: "hsl(var(--foreground))",
    borderRadius: "calc(var(--radius) - 2px)",
    zIndex: "10",
  },
  ".cm-panels-top": { borderBottom: "1px solid hsl(var(--border))" },
  ".cm-panel.cm-search": { padding: "0.5rem 2rem 0.5rem 0.75rem", fontSize: "13px" },
  ".cm-panel.cm-search label": { fontSize: "12px", textTransform: "capitalize" },
  ".cm-panel.cm-search [name=close]": { fontSize: "18px", top: "4px", right: "10px" },
  ".cm-textfield": {
    backgroundColor: "transparent",
    border: "1px solid hsl(var(--input))",
    borderRadius: "4px",
    padding: "3px 8px",
    fontSize: "13px",
  },
  ".cm-button": {
    backgroundColor: "hsl(var(--secondary))",
    backgroundImage: "none",
    border: "none",
    borderRadius: "4px",
    padding: "4px 8px",
    fontSize: "12px",
    textTransform: "capitalize",
  },
});
