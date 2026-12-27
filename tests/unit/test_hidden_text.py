import pytest
from docling_core.types.doc.document import (
    ContentLayer,
    DoclingDocument,
    ImageRef,
    PictureItem,
)
from docling_core.types.doc.labels import DocItemLabel, GroupLabel
from PIL import Image

from engine.ingestion import hidden_text
from engine.ingestion.hidden_text import add_hidden_text


@pytest.fixture
def read(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """Replace the OCR engine, which only the parse image ships."""
    sizes: list[tuple[int, int]] = []

    def fake(image: Image.Image) -> str:
        sizes.append(image.size)
        return "Rollback limit is 15 minutes"

    monkeypatch.setattr(hidden_text, "_ocr", fake)
    return sizes


def _picture(doc: DoclingDocument, size: tuple[int, int], color: str = "white") -> PictureItem:
    return doc.add_picture(image=ImageRef.from_pil(Image.new("RGB", size, color), dpi=72))


def _body(doc: DoclingDocument) -> list[str]:
    return [item.text for item, _ in doc.iterate_items() if hasattr(item, "text")]


def test_picture_text_is_added_next_to_the_picture(read: list) -> None:
    doc = DoclingDocument(name="guide")
    doc.add_text(label=DocItemLabel.TEXT, text="Before")
    _picture(doc, (400, 200))
    doc.add_text(label=DocItemLabel.TEXT, text="After")

    add_hidden_text(doc, speaker_notes=True)

    assert _body(doc) == ["Before", "Text in picture: Rollback limit is 15 minutes", "After"]


def test_icons_are_skipped_and_repeated_pictures_read_once(read: list) -> None:
    doc = DoclingDocument(name="deck")
    _picture(doc, (16, 16))
    for _ in range(3):
        _picture(doc, (400, 200))
    _picture(doc, (400, 200), "black")

    add_hidden_text(doc, speaker_notes=True)

    assert read == [(400, 200), (400, 200)]
    assert len(_body(doc)) == 2


def test_text_already_read_inside_a_picture_is_kept(read: list) -> None:
    doc = DoclingDocument(name="scan")
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="Figure 1")
    picture = doc.add_picture(caption=caption)
    doc.add_text(label=DocItemLabel.TEXT, text="Staging, then approval", parent=picture)

    add_hidden_text(doc, speaker_notes=True)

    assert "Text in picture: Staging, then approval" in _body(doc)
    assert read == []


def test_one_unreadable_picture_does_not_fail_the_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(image: Image.Image) -> str:
        raise ValueError("bad image")

    monkeypatch.setattr(hidden_text, "_ocr", broken)
    doc = DoclingDocument(name="guide")
    doc.add_text(label=DocItemLabel.TEXT, text="Before")
    _picture(doc, (400, 200))

    add_hidden_text(doc, speaker_notes=True)

    assert _body(doc) == ["Before"]


def test_reading_stops_at_the_time_limit(read: list, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hidden_text, "PICTURE_SECONDS", 0.0)
    doc = DoclingDocument(name="deck")
    _picture(doc, (400, 200))

    add_hidden_text(doc, speaker_notes=True)

    assert read == []


def test_speaker_notes_are_included_but_comments_are_not(read: list) -> None:
    doc = DoclingDocument(name="deck")
    doc.add_text(label=DocItemLabel.TEXT, text="Slide text")
    doc.add_text(
        label=DocItemLabel.TEXT,
        text="The contract is under dispute.",
        content_layer=ContentLayer.NOTES,
    )
    comments = doc.add_group(label=GroupLabel.COMMENT_SECTION, content_layer=ContentLayer.NOTES)
    doc.add_comment(text="[author: A]: fix this typo", targets=None, parent=comments)

    add_hidden_text(doc, speaker_notes=True)

    assert _body(doc) == ["Slide text", "Speaker notes: The contract is under dispute."]


def _workbook(*sheets: tuple[str, ContentLayer]) -> DoclingDocument:
    doc = DoclingDocument(name="report")
    for name, layer in sheets:
        group = doc.add_group(label=GroupLabel.SHEET, name=name, content_layer=layer)
        doc.add_text(
            label=DocItemLabel.TEXT, text=f"{name} rows", parent=group, content_layer=layer
        )
    return doc


def test_every_visible_sheet_gets_its_name() -> None:
    doc = _workbook(
        ("North", ContentLayer.BODY),
        ("Drafts", ContentLayer.INVISIBLE),
        ("South", ContentLayer.BODY),
    )
    doc.add_group(label=GroupLabel.SHEET, name="Empty")

    add_hidden_text(doc, speaker_notes=False)

    assert _body(doc) == ["Sheet: North", "North rows", "Sheet: South", "South rows"]


def test_the_default_name_of_a_single_sheet_is_left_out() -> None:
    doc = _workbook(("Sheet1", ContentLayer.BODY))

    add_hidden_text(doc, speaker_notes=False)

    assert _body(doc) == ["Sheet1 rows"]
