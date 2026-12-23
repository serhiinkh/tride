/** The settings block some Markdown files start with, between two `---` lines.
 *  A formatted editor would read it as a rule and a heading, so it is kept apart. */
const FRONT_MATTER =
  /^---[ \t]*\r?\n(?=[ \t]*(?:#|[\w"'-]+[ \t]*:))[\s\S]*?\r?\n---[ \t]*(?:\r?\n[ \t]*)*(?:\r?\n|$)/;

export function splitFrontMatter(markdown: string): [frontMatter: string, body: string] {
  const frontMatter = FRONT_MATTER.exec(markdown)?.[0] ?? "";
  return [frontMatter, markdown.slice(frontMatter.length)];
}

const PARTS = /^(---[ \t]*\r?\n)([\s\S]*?)(\r?\n---[ \t]*(?:\r?\n[\s\S]*)?)$/;

/** The text between the `---` lines, always with `\n` line ends. */
export function readSettings(frontMatter: string): string {
  return (PARTS.exec(frontMatter)?.[2] ?? "").replaceAll("\r\n", "\n");
}

/** Put edited settings back between the original `---` lines. Clearing all
 *  settings removes the block, because an empty one would read as two rules. */
export function writeSettings(frontMatter: string, settings: string): string {
  const parts = PARTS.exec(frontMatter);
  if (!parts || settings === readSettings(frontMatter)) return frontMatter;
  const trimmed = settings.replace(/^(?:[ \t]*\n)+/, "").trimEnd();
  if (!trimmed) return "";
  const text = parts[1].endsWith("\r\n") ? trimmed.replaceAll("\n", "\r\n") : trimmed;
  return parts[1] + text + parts[3];
}
