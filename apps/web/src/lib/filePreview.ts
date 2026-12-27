const IMAGE_TYPES: Record<string, string> = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".bmp": "image/bmp",
};

export type FilePreview =
  | { kind: "pdf" | "image"; mimeType: string }
  /** The text Tride extracted. */
  | { kind: "text" };

/** How to show a file. Only these types reach the browser as files, and the type comes
 *  from here and not from the upload. HTML and everything else is shown as text, because
 *  it could contain scripts. */
export function filePreview(filename: string): FilePreview {
  const extension = fileExtension(filename);
  if (extension === ".pdf") return { kind: "pdf", mimeType: "application/pdf" };
  const mimeType = IMAGE_TYPES[extension];
  return mimeType ? { kind: "image", mimeType } : { kind: "text" };
}

/** Files whose text is not Markdown keep their own line breaks. */
export function isPlainTextFile(filename: string): boolean {
  return [".txt", ".html", ".htm", ".adoc", ".tex"].includes(fileExtension(filename));
}

export function fileExtension(filename: string): string {
  const dot = filename.lastIndexOf(".");
  return dot < 0 ? "" : filename.slice(dot).toLowerCase();
}

/** "meeting_notes" becomes "Meeting notes". Null when Tride could not tell. */
export function documentKindLabel(kind: string | null | undefined): string | null {
  if (!kind || kind === "unknown") return null;
  const words = kind.replaceAll("_", " ");
  return words[0].toUpperCase() + words.slice(1);
}

/** Tride extracts one line per paragraph, list item or table row, without empty lines
 *  between them. Markdown would join such lines, so separate them. */
export function separateBlocks(text: string): string {
  const kind = (marked: string) => {
    // Without the marks that `markQuote` puts around a quote.
    const line = marked.replace(/[\u2983\u2984]/g, "");
    return line.startsWith("|") ? "table" : /^\s*([-*+]|\d+[.)])\s/.test(line) ? "list" : "text";
  };
  const lines = text.split("\n");
  let inCode = false;
  return lines
    .map((line, n) => {
      const wasInCode = inCode;
      if (line.trimStart().startsWith("```")) inCode = !inCode;
      const before = lines[n - 1];
      if (!before?.trim() || !line.trim() || wasInCode) return line;
      const together = kind(line) !== "text" && kind(line) === kind(before);
      return together ? line : `\n${line}`;
    })
    .join("\n");
}
