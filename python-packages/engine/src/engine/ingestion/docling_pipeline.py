"""Docling-backed document parser + chunker.

Stage 1 of ingestion. Heavy on CPU + model load; runs inside the parse service.
Returns plain dicts so callers don't depend on Docling types.
"""

import re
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
        super().__init__(f"document has {word_count:,} words, exceeds limit of {limit:,}")
        self.word_count = word_count
        self.limit = limit


@dataclass
class ParsedChunk:
    ordinal: int
    content: str
    page_no: int | None
    token_count: int | None


PLAIN_TEXT_EXTENSIONS = frozenset({".md", ".markdown", ".txt"})
_DEFAULT_TEXT_CHUNK_TOKENS = 450
# The line under a Markdown table header, such as `| --- | :-: |`.
_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")


@lru_cache
def _converter():
    from docling.document_converter import DocumentConverter

    return DocumentConverter()


@lru_cache
def _chunker(max_tokens: int | None, merge_peers: bool):
    from docling.chunking import HybridChunker

    from engine.ingestion.table_serializer import RowTableSerializerProvider

    # Docling drops a heading with no text below it, such as a title-only slide.
    kwargs: dict[str, Any] = {"merge_peers": merge_peers, "always_emit_headings": True}
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    chunker = HybridChunker(**kwargs)
    chunker.serializer_provider = RowTableSerializerProvider(chunker.tokenizer)
    return chunker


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
    if suffix.lower() in PLAIN_TEXT_EXTENSIONS:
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

        # lazy: docling-core is heavy, and only the parse service needs this.
        from engine.ingestion.hidden_text import add_hidden_text

        add_hidden_text(doc, speaker_notes=suffix.lower() == ".pptx")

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
            text = chunker.contextualize(chunk=chunk).strip()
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


def _parse_plain_text(*, filename: str, data: bytes, max_tokens: int) -> list[ParsedChunk]:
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
        raw_chunks.extend(_split_text_section(prefix=prefix, body=body, max_tokens=max_tokens))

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


def _split_text_section(*, prefix: list[str], body: str, max_tokens: int) -> list[str]:
    max_tokens = max(50, max_tokens)
    prefix_text = "\n".join(prefix).strip()
    if prefix_text:
        prefix_text += "\n"

    chunks = _split_lines(prefix=prefix_text, body=body, max_tokens=max_tokens)
    if len(chunks) > 1:
        parts = _subsections(body)
        if any(part.titles for part in parts):
            chunks = _pack_subsections(parts, prefix=prefix_text, max_tokens=max_tokens)
    return [chunk.strip() for chunk in chunks if chunk.strip()]


def _split_lines(*, prefix: str, body: str, max_tokens: int) -> list[str]:
    chunker = _line_text_chunker(max_tokens=max_tokens, prefix=prefix)
    chunks = chunker.chunk_text(body.splitlines(keepends=True))
    if len(chunks) > 1:
        chunks = _repeat_table_headers(chunks, prefix=prefix, body=body, max_tokens=max_tokens)
    return chunks


@dataclass
class _Subsection:
    # Every `###` or deeper title above the text, outermost first, with its line
    # number, because two subsections can share a title.
    titles: list[tuple[int, str]]
    text: str


def _subsections(body: str) -> list[_Subsection]:
    """Split a section at its `###` and deeper titles."""
    parts: list[_Subsection] = []
    levels: list[int] = []
    titles: list[tuple[int, str]] = []
    lines: list[str] = []
    code_fence: tuple[str, int] | None = None

    def flush() -> None:
        text = "\n".join(lines).strip("\n")
        if text or titles:
            parts.append(_Subsection(titles=list(titles), text=text))
        lines.clear()

    for number, line in enumerate(body.splitlines()):
        fence = _markdown_code_fence(line)
        if code_fence is not None:
            if fence and fence[0] == code_fence[0] and fence[1] >= code_fence[1]:
                code_fence = None
        elif fence:
            code_fence = fence
        elif heading := _markdown_heading(line):
            flush()
            while levels and levels[-1] >= heading[0]:
                levels.pop()
                titles.pop()
            levels.append(heading[0])
            titles.append((number, line.strip()))
            continue
        lines.append(line)
    flush()
    # A title directly followed by a deeper one is repeated with the deeper one.
    return [
        part
        for part, following in zip(parts, [*parts[1:], None], strict=True)
        if part.text or following is None or following.titles[: len(part.titles)] != part.titles
    ]


def _pack_subsections(parts: list[_Subsection], *, prefix: str, max_tokens: int) -> list[str]:
    """Fill chunks with whole subsections, and repeat the titles when one is split.

    No chunk starts in the middle of a subsection without its titles, and no
    title is left at the end of a chunk without its text.
    """
    tokenizer = _line_text_tokenizer(max_tokens)

    def fits(text: str) -> bool:
        return tokenizer.count_tokens(prefix + text) <= max_tokens

    chunks: list[str] = []
    current = ""
    shown: list[tuple[int, str]] = []  # titles above the end of `current`
    for part in parts:
        if current:
            new_titles = [title for title in part.titles if title not in shown]
            addition = "\n\n".join([*(line for _, line in new_titles), part.text])
            if fits(f"{current}\n\n{addition}"):
                current = f"{current}\n\n{addition}"
                shown = part.titles
                continue
            chunks.append(prefix + current)

        titles = "".join(f"{line}\n" for _, line in part.titles)
        shown = part.titles
        current = f"{titles}\n{part.text}" if titles else part.text
        if fits(current):
            continue

        # Titles that would fill half of every chunk are not repeated.
        repeat = tokenizer.count_tokens(prefix + titles) <= max_tokens // 2
        split_prefix = prefix + titles if repeat else prefix
        pieces = _split_lines(
            prefix=split_prefix, body=part.text if repeat else current, max_tokens=max_tokens
        )
        current = ""
        # Later subsections can fill up the last piece.
        if pieces and pieces[-1].startswith(prefix):
            current = pieces.pop()[len(prefix) :].strip("\n")
        chunks.extend(pieces)
    if current:
        chunks.append(prefix + current)
    return chunks


def _repeat_table_headers(
    chunks: list[str], *, prefix: str, body: str, max_tokens: int
) -> list[str]:
    """Add the column names to chunks that start inside a Markdown table.

    The added lines may push a chunk slightly over `max_tokens`, which is far
    below what the embedding model accepts. Very long headers are not repeated.
    """
    headers = _table_headers_by_offset(body)
    if not headers or not all(chunk.startswith(prefix) for chunk in chunks):
        return chunks

    tokenizer = _line_text_tokenizer(max_tokens)
    out: list[str] = []
    offset = 0
    for chunk in chunks:
        text = chunk[len(prefix) :]
        header = headers.get(offset)
        if header and tokenizer.count_tokens(header) <= max_tokens // 2:
            chunk = prefix + header + text
        out.append(chunk)
        offset += len(text)
    return out


def _table_headers_by_offset(body: str) -> dict[int, str]:
    """Map the start of each table row in `body` to the header lines above it."""
    lines = body.splitlines(keepends=True)
    headers: dict[int, str] = {}
    code_fence: tuple[str, int] | None = None
    header = ""
    offset = 0
    for i, line in enumerate(lines):
        fence = _markdown_code_fence(line)
        if code_fence is not None:
            if fence and fence[0] == code_fence[0] and fence[1] >= code_fence[1]:
                code_fence = None
        elif fence:
            code_fence = fence
            header = ""
        elif "|" not in line:
            header = ""
        elif header:
            headers[offset] = header
        elif i > 0 and "|" in lines[i - 1] and _TABLE_SEPARATOR.match(line):
            headers[offset] = lines[i - 1]
            header = lines[i - 1] + line
        offset += len(line)
    return headers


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
