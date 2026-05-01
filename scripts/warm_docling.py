"""Bake Docling model weights into the container image layer.

Runs at image build time. Triggers Docling's lazy model downloads so they
land in /root/.cache and ship inside the image, eliminating the HuggingFace
pull on first request.

Uses an in-memory tiny HTML doc so we don't need to ship a binary sample.
"""

from pathlib import Path

from docling.document_converter import DocumentConverter

sample = Path("/tmp/warm.html")
sample.write_text(
    "<html><body><h1>warm</h1><p>warm up the docling pipeline.</p></body></html>"
)

DocumentConverter().convert(str(sample))
