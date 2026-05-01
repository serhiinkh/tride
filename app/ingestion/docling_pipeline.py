"""Docling-backed document parser + chunker.

Stage 1 of ingestion. Heavy on CPU + model load; runs only inside the worker.
Returns plain dicts so callers don't depend on Docling types.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any


@dataclass
class ParsedChunk:
    ordinal: int
    content: str
    page_no: int | None
    token_count: int | None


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
    with NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(data)
        tmp_path = tmp.name

    try:
        result = _converter().convert(tmp_path)
        doc = result.document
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


def _chunk_page_no(chunk) -> int | None:
    # Docling chunks expose source items with bounding boxes that carry page numbers.
    items = getattr(getattr(chunk, "meta", None), "doc_items", None) or []
    for item in items:
        for prov in getattr(item, "prov", []) or []:
            page = getattr(prov, "page_no", None)
            if page is not None:
                return int(page)
    return None
