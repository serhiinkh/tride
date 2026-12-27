"""Bring text into a Docling document that its chunker would skip.

Docling keeps pictures, speaker notes and sheet names in the document, but the chunker only
reads the main text. Without this step their content is lost without a trace.
"""

import hashlib
import logging
import time
from functools import lru_cache
from typing import Any

from docling_core.types.doc.document import (
    ContentLayer,
    DoclingDocument,
    PictureItem,
    TextItem,
)
from docling_core.types.doc.labels import DocItemLabel, GroupLabel

log = logging.getLogger(__name__)

# Icons and lines. They hold no readable text.
MIN_PICTURE_WIDTH = 60
MIN_PICTURE_HEIGHT = 20
# The parse request times out after 600 seconds, and the document itself needs
# time too. Pictures after this limit are skipped.
PICTURE_SECONDS = 240.0


def add_hidden_text(doc: DoclingDocument, *, speaker_notes: bool) -> None:
    if speaker_notes:
        _add_speaker_notes(doc)
    _add_sheet_names(doc)
    _add_picture_text(doc)


def _add_sheet_names(doc: DoclingDocument) -> None:
    """A title above each sheet, which the chunker repeats in every chunk of the sheet."""
    sheets = [
        group
        for group in doc.groups
        if group.label == GroupLabel.SHEET
        and group.content_layer == ContentLayer.BODY
        and group.children
    ]
    if len(sheets) == 1 and sheets[0].name == "Sheet1":
        return
    for sheet in sheets:
        doc.insert_heading(
            sibling=sheet.children[0].resolve(doc), text=f"Sheet: {sheet.name}", after=False
        )


def _add_speaker_notes(doc: DoclingDocument) -> None:
    for item in doc.texts:
        if item.content_layer != ContentLayer.NOTES:
            continue
        # Review comments share the notes layer, inside their own group.
        parent = item.parent.resolve(doc) if item.parent else None
        if getattr(parent, "label", None) != GroupLabel.COMMENT_SECTION:
            item.text = f"Speaker notes: {item.text}"
            item.content_layer = ContentLayer.BODY


def _add_picture_text(doc: DoclingDocument) -> None:
    pictures = [item for item, _ in doc.iterate_items() if isinstance(item, PictureItem)]
    # A logo repeated on every slide is read and added once.
    seen: set[str] = set()
    deadline = time.monotonic() + PICTURE_SECONDS
    for index, picture in enumerate(pictures):
        text = _text_inside(picture, doc)
        if not text and picture.image is not None:
            if time.monotonic() >= deadline:
                log.warning("skipped reading %d pictures: out of time", len(pictures) - index)
                break
            text = _read_picture(picture, doc, seen)
        if text:
            doc.insert_text(
                sibling=picture,
                label=DocItemLabel.TEXT,
                text=f"Text in picture: {text}",
                prov=picture.prov[0] if picture.prov else None,
            )


def _text_inside(picture: PictureItem, doc: DoclingDocument) -> str:
    """Text that Docling already read inside a picture, for PDF and image files."""
    captions = {caption.cref for caption in picture.captions}
    parts = [
        item.text.strip()
        for item, _ in doc.iterate_items(root=picture, traverse_pictures=True)
        if isinstance(item, TextItem) and item.self_ref not in captions
    ]
    return "\n".join(part for part in parts if part)


def _read_picture(picture: PictureItem, doc: DoclingDocument, seen: set[str]) -> str:
    try:
        image = picture.get_image(doc)
        if image is None or image.width < MIN_PICTURE_WIDTH or image.height < MIN_PICTURE_HEIGHT:
            return ""
        image = image.convert("RGB")
        digest = hashlib.sha256(image.tobytes()).hexdigest()
        if digest in seen:
            return ""
        seen.add(digest)
        return _ocr(image)
    except Exception:
        # One unreadable picture must not fail the whole document.
        log.warning("could not read a picture", exc_info=True)
        return ""


def _ocr(image: Any) -> str:
    # lazy: only the parse image ships numpy and the OCR engine.
    import numpy as np

    # RapidOCR expects the colour order used by OpenCV.
    result = _ocr_engine()(np.asarray(image)[:, :, ::-1])
    return "\n".join(line.strip() for line in result.txts or () if line.strip())


@lru_cache
def _ocr_engine():
    # lazy: only the parse image ships the OCR engine, with its models.
    from rapidocr import RapidOCR

    return RapidOCR()
