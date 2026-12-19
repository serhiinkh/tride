"""Shared normalization for automatically generated document tags."""

from collections.abc import Iterable
import re

# Keep in sync with web/src/lib/fileTags.ts for legacy API responses.
_ACRONYMS = frozenset(
    "AI API AWS CI CD CPU CRM CSS CSV CTO DB DNS DOCX ERP ETL GDPR GPU HTML HTTP HTTPS "
    "ID IAM IP ISO IT JSON JWT KPI LLM MCP ML OCR PDF PII QA RAG RBAC REST RPC SDK "
    "SEO SLA SQL SSH SSL SSO TCP TLS UI URI URL UX UUID VPN XML YAML".split()
)


def sentence_case_tag(value: str) -> str:
    text = re.sub(
        r"[A-Za-z0-9]+",
        lambda match: (
            match.group().upper() if match.group().upper() in _ACRONYMS else match.group().lower()
        ),
        value.lower(),
    )
    return re.sub(r"[^\W\d_]", lambda match: match.group().upper(), text, count=1)


def normalize_tags(values: Iterable[str], *, vocabulary: Iterable[str] = ()) -> list[str]:
    def clean(value: str) -> str:
        return sentence_case_tag(" ".join(value.split())[:64].strip())

    canonical = {}
    for value in vocabulary:
        if isinstance(value, str) and (text := clean(value)):
            canonical.setdefault(text.casefold(), text)
    tags: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            continue
        text = clean(value)
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            tags.append(canonical.get(key, text))
    return tags
