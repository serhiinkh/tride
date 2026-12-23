/** The settings block some Markdown files start with, between two `---` lines.
 *  A formatted editor would read it as a rule and a heading, so it is kept apart. */
const FRONT_MATTER =
  /^---[ \t]*\r?\n(?=[ \t]*(?:#|[\w"'-]+[ \t]*:))[\s\S]*?\r?\n---[ \t]*(?:\r?\n[ \t]*)*(?:\r?\n|$)/;

export function splitFrontMatter(markdown: string): [frontMatter: string, body: string] {
  const frontMatter = FRONT_MATTER.exec(markdown)?.[0] ?? "";
  return [frontMatter, markdown.slice(frontMatter.length)];
}
