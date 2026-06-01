"""Warm Docling/RapidOCR artifacts for the Tride parse image.

Run during the parse Docker build. The goal is to force model/tokenizer/OCR
artifacts into the image layer so Cloud Run cold starts do not fetch them from
Hugging Face or ModelScope during a user upload.
"""

from __future__ import annotations

from engine.ingestion.docling_pipeline import parse_and_chunk


SAMPLE_PDF = b"""%PDF-1.4
1 0 obj
<< /Type /Catalog /Pages 2 0 R >>
endobj
2 0 obj
<< /Type /Pages /Kids [3 0 R] /Count 1 >>
endobj
3 0 obj
<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>
endobj
4 0 obj
<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>
endobj
5 0 obj
<< /Length 96 >>
stream
BT
/F1 18 Tf
72 720 Td
(Tride parse warmup document.) Tj
0 -28 Td
(This sample initializes Docling PDF, OCR, layout, and chunking paths.) Tj
ET
endstream
endobj
xref
0 6
0000000000 65535 f 
0000000009 00000 n 
0000000058 00000 n 
0000000115 00000 n 
0000000241 00000 n 
0000000311 00000 n 
trailer
<< /Root 1 0 R /Size 6 >>
startxref
458
%%EOF
"""


def main() -> None:
    chunks = parse_and_chunk(
        filename="tride-warmup.pdf",
        data=SAMPLE_PDF,
        chunking_strategy={"type": "hybrid", "max_tokens": 256},
    )
    if not chunks:
        raise RuntimeError("parse warmup produced no chunks")
    print(f"warm_parse_models: parsed {len(chunks)} chunks")


if __name__ == "__main__":
    main()
