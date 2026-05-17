"""Docling-backed document parser + chunker.

Stage 1 of ingestion. Heavy on CPU + model load; runs only inside the worker.
Returns plain dicts so callers don't depend on Docling types.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from engine.config import get_settings


class DocumentTooLargeError(ValueError):
    """Raised when the parsed document exceeds the configured word cap.

    Caught by the worker and converted into a `failed` StoreFile status with
    a human-readable error message — no embedding work happens.
    """

    def __init__(self, word_count: int, limit: int) -> None:
        super().__init__(
            f"document has {word_count:,} words, exceeds limit of {limit:,}"
        )
        self.word_count = word_count
        self.limit = limit


@dataclass
class ParsedChunk:
    ordinal: int
    content: str
    page_no: int | None
    token_count: int | None


_PLAIN_TEXT_EXTENSIONS = frozenset({".md", ".markdown", ".txt"})
_DEFAULT_TEXT_CHUNK_TOKENS = 450


@lru_cache
def _converter():
    from docling.document_converter import DocumentConverter

    return DocumentConverter()


@lru_cache
def _chunker(max_tokens: int | None, merge_peers: bool):
    from docling.chunking import HybridChunker

    kwargs: dict[str, Any] = {"merge_peers": merge_peers}
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    return HybridChunker(**kwargs)


def parse_and_chunk(
    *,
    filename: str,
    data: bytes,
    chunking_strategy: dict[str, Any] | None,
) -> list[ParsedChunk]:
    """Convert document bytes via Docling, then chunk into bite-sized pieces."""
    strat = chunking_strategy or {"type": "auto"}
    max_tokens = strat.get("max_tokens") if strat.get("type") == "hybrid" else None
    merge_peers = bool(strat.get("merge_peers", True)) if strat.get("type") == "hybrid" else True

    suffix = Path(filename).suffix or ".bin"
    if suffix.lower() in _PLAIN_TEXT_EXTENSIONS:
        return _parse_plain_text(
            filename=filename,
            data=data,
            max_tokens=max_tokens or _DEFAULT_TEXT_CHUNK_TOKENS,
        )

    with NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(data)
        tmp_path = tmp.name

    try:
        result = _converter().convert(tmp_path)
        doc = result.document

        # Word-count guard — runs BEFORE chunking. The HybridChunker
        # tokenizes every chunk against an HF tokenizer and silently spends
        # minutes on huge CSVs / spreadsheet exports. Better to fail loudly
        # here than burn embed quota on a doc the user didn't realise was
        # 50K rows long.
        word_limit = get_settings().max_doc_words
        word_count = _count_words(doc.export_to_text())
        if word_count > word_limit:
            raise DocumentTooLargeError(word_count, word_limit)

        chunker = _chunker(max_tokens, merge_peers)

        out: list[ParsedChunk] = []
        for i, chunk in enumerate(chunker.chunk(doc)):
            text = chunker.contextualize(chunk=chunk)
            page_no = _chunk_page_no(chunk)
            out.append(
                ParsedChunk(
                    ordinal=i,
                    content=text,
                    page_no=page_no,
                    token_count=None,
                )
            )
        return out
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def _count_words(text: str) -> int:
    # Whitespace split is fine for a denial gate — we don't need linguistic
    # accuracy, just a fast cardinality bound.
    return len(text.split())


def _parse_plain_text(
    *, filename: str, data: bytes, max_tokens: int
) -> list[ParsedChunk]:
    """Chunk Markdown/plain-text directly.

    Docling's document conversion is useful for PDFs and Office files, but its
    Markdown conversion can duplicate nested list items before chunking. Text
    sources are already structured and UTF-8 in Tride, so keep the raw text and
    apply Docling's line-based token chunker directly.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ValueError("text document is not valid UTF-8") from e

    word_limit = get_settings().max_doc_words
    word_count = _count_words(text)
    if word_count > word_limit:
        raise DocumentTooLargeError(word_count, word_limit)

    sections = _markdown_sections(filename, text)
    raw_chunks: list[str] = []
    for prefix, body in sections:
        raw_chunks.extend(
            _split_text_section(prefix=prefix, body=body, max_tokens=max_tokens)
        )

    return [
        ParsedChunk(ordinal=i, content=chunk, page_no=None, token_count=None)
        for i, chunk in enumerate(raw_chunks)
        if chunk.strip()
    ]


def _markdown_sections(filename: str, text: str) -> list[tuple[list[str], str]]:
    title = Path(filename).stem
    section_title: str | None = None
    code_fence: tuple[str, int] | None = None
    body: list[str] = []
    sections: list[tuple[list[str], str]] = []

    def flush() -> None:
        content = "\n".join(body).strip()
        if not content:
            body.clear()
            return
        prefix = [title]
        if section_title and section_title != title:
            prefix.append(section_title)
        sections.append((prefix, content))
        body.clear()

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        fence = _markdown_code_fence(line)
        if code_fence is not None:
            body.append(line)
            fence_char, fence_len = code_fence
            if fence and fence[0] == fence_char and fence[1] >= fence_len:
                code_fence = None
            continue
        if fence:
            code_fence = fence
            body.append(line)
            continue

        heading = _markdown_heading(line)
        if heading is None:
            body.append(line)
            continue

        level, text_content = heading
        if level == 1:
            flush()
            title = text_content
            section_title = None
        elif level == 2:
            flush()
            section_title = text_content
        else:
            body.append(line)
    flush()

    if sections:
        return sections

    stripped = text.strip()
    return [([title], stripped)] if stripped else []


def _markdown_code_fence(line: str) -> tuple[str, int] | None:
    stripped = line.lstrip()
    if stripped.startswith("```"):
        return ("`", len(stripped) - len(stripped.lstrip("`")))
    if stripped.startswith("~~~"):
        return ("~", len(stripped) - len(stripped.lstrip("~")))
    return None


def _markdown_heading(line: str) -> tuple[int, str] | None:
    stripped = line.lstrip()
    if not stripped.startswith("#"):
        return None
    marker = stripped.split(" ", 1)[0]
    if not marker or set(marker) != {"#"} or len(marker) > 6:
        return None
    if len(stripped) == len(marker):
        return None
    return len(marker), stripped[len(marker) :].strip()


def _split_text_section(
    *, prefix: list[str], body: str, max_tokens: int
) -> list[str]:
    max_tokens = max(50, max_tokens)
    prefix_text = "\n".join(prefix).strip()
    if prefix_text:
        prefix_text += "\n"

    chunker = _line_text_chunker(max_tokens=max_tokens, prefix=prefix_text)
    chunks = chunker.chunk_text(body.splitlines(keepends=True))
    return [chunk.strip() for chunk in chunks if chunk.strip()]


def _line_text_chunker(*, max_tokens: int, prefix: str):
    # lazy: docling-core pulls tokenizer dependencies; avoid that at module import.
    from docling_core.transforms.chunker.line_chunker import LineBasedTokenChunker

    return LineBasedTokenChunker(
        tokenizer=_line_text_tokenizer(max_tokens),
        prefix=prefix,
        omit_prefix_on_overflow=False,
    )


@lru_cache
def _line_text_tokenizer(max_tokens: int):
    # lazy: tokenizer construction may touch Hugging Face cache/network metadata.
    from docling_core.transforms.chunker.tokenizer.huggingface import (
        HuggingFaceTokenizer,
        get_default_tokenizer,
    )

    default = get_default_tokenizer()
    return HuggingFaceTokenizer(tokenizer=default.tokenizer, max_tokens=max_tokens)


def _chunk_page_no(chunk) -> int | None:
    # Docling chunks expose source items with bounding boxes that carry page numbers.
    items = getattr(getattr(chunk, "meta", None), "doc_items", None) or []
    for item in items:
        for prov in getattr(item, "prov", []) or []:
            page = getattr(prov, "page_no", None)
            if page is not None:
                return int(page)
    return None
