import type { ProjectFile } from "@/lib/api";

// Keep in sync with engine/document_tags.py for legacy API responses.
const ACRONYMS = new Set((
  "AI API AWS CI CD CPU CRM CSS CSV CTO DB DNS DOCX ERP ETL GDPR GPU HTML HTTP HTTPS " +
  "ID IAM IP ISO IT JSON JWT KPI LLM MCP ML OCR PDF PII QA RAG RBAC REST RPC SDK " +
  "SEO SLA SQL SSH SSL SSO TCP TLS UI URI URL UX UUID VPN XML YAML"
).split(" "));

export function sentenceCaseTag(value: string): string {
  return value.toLowerCase()
    .replace(/[a-z0-9]+/g, (word) => ACRONYMS.has(word.toUpperCase()) ? word.toUpperCase() : word)
    .replace(/\p{L}/u, (letter) => letter.toUpperCase());
}

/** Old API responses still expose the generated category on attachments. */
export function fileTags(file: Pick<ProjectFile, "tags" | "attachments">): string[] {
  const values = [
    ...file.attachments.map((attachment) => attachment.label),
    ...(file.tags ?? []),
  ];
  const seen = new Set<string>();
  return values.flatMap((value) => {
    const tag = value?.trim().replace(/\s+/g, " ");
    if (!tag || seen.has(tag.toLowerCase())) return [];
    seen.add(tag.toLowerCase());
    return [sentenceCaseTag(tag)];
  });
}
