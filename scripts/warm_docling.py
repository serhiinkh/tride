"""Bake Docling model weights into the container image layer.

Runs at image build time. Triggers Docling's lazy model downloads so they
land in /root/.cache and ship inside the image, eliminating the HuggingFace
pull on first request.

Uses a minimal PDF so the PDF pipeline (StandardPdfPipeline) and its models
(docling-layout-heron, TableFormer, etc.) are all downloaded and cached.
HTML was previously used but only warms the HTML pipeline, missing the PDF
layout model entirely.
"""

import zlib
from pathlib import Path

from docling.document_converter import DocumentConverter


def _minimal_pdf() -> bytes:
    """Return a minimal but valid single-page PDF with one text string.

    Pure Python — no external tools required at build time.
    """
    # Compressed content stream: BT ... ET with a single text line
    stream_raw = b"BT /F1 12 Tf 72 720 Td (Docling warm-up) Tj ET"
    stream_data = zlib.compress(stream_raw)
    stream_len = len(stream_data)

    objects: list[bytes] = []

    def obj(n: int, body: bytes) -> int:
        objects.append(f"{n} 0 obj\n".encode() + body + b"\nendobj\n")
        return n

    obj(1, b"<< /Type /Catalog /Pages 2 0 R >>")
    obj(2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    obj(
        3,
        (
            b"<< /Type /Page /Parent 2 0 R "
            b"/MediaBox [0 0 612 792] "
            b"/Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>"
        ),
    )
    obj(
        4,
        (
            f"<< /Filter /FlateDecode /Length {stream_len} >>\nstream\n".encode()
            + stream_data
            + b"\nendstream"
        ),
    )
    obj(
        5,
        (
            b"<< /Type /Font /Subtype /Type1 "
            b"/BaseFont /Helvetica "
            b"/Encoding /WinAnsiEncoding >>"
        ),
    )

    header = b"%PDF-1.4\n"
    body = b"".join(objects)
    xref_offset = len(header) + len(body)

    xref = b"xref\n0 6\n0000000000 65535 f \n"
    pos = len(header)
    for o in objects:
        xref += f"{pos:010d} 00000 n \n".encode()
        pos += len(o)

    trailer = (
        b"trailer\n<< /Size 6 /Root 1 0 R >>\n"
        b"startxref\n" + str(xref_offset).encode() + b"\n%%EOF\n"
    )

    return header + body + xref + trailer


sample = Path("/tmp/warm.pdf")
sample.write_bytes(_minimal_pdf())

print("warm_docling: converting sample PDF to trigger model downloads…")
result = DocumentConverter().convert(str(sample))
print(f"warm_docling: conversion done — {len(result.document.texts)} text items extracted")

# Also warm the HybridChunker so sentence-transformers/all-MiniLM-L6-v2 is
# downloaded and cached. Without this, HF_HUB_OFFLINE=1 breaks chunking at
# runtime because the tokenizer weights are never baked into the image.
print("warm_docling: warming HybridChunker (sentence-transformers)…")
from docling.chunking import HybridChunker  # noqa: E402
chunker = HybridChunker(merge_peers=True)
chunks = list(chunker.chunk(result.document))
print(f"warm_docling: chunking done — {len(chunks)} chunks produced")

