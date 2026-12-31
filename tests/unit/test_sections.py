from uuid import uuid4

import pytest

from engine.ingestion.docling_pipeline import parse_and_chunk
from engine.ingestion.sections import split_chunks, split_markdown

pytestmark = pytest.mark.usefixtures("offline_tokenizer")


def _split(text, name="rules.md"):
    parsed = parse_and_chunk(filename=name, data=text.encode(), chunking_strategy=None)
    chunks = [(uuid4(), chunk.content) for chunk in parsed]
    return split_markdown(name, text, chunks), dict(chunks)


def test_short_statements_are_sections_and_empty_ones_are_not() -> None:
    sections, chunks = _split(
        "# Rules\n\n## Refund limit\n\n30 days\n\n## Later\n\n## Pay\n\nCard only."
    )
    assert [(s.title, s.text) for s in sections] == [
        ("Refund limit", "30 days"),
        ("Pay", "Card only."),
    ]


def test_every_section_knows_the_chunks_with_its_text() -> None:
    text = "# Log\n\n" + "".join(
        f"### D-{n} — Entry {n}\n\n{f'Sentence {n} about the plan. ' * 30}\n\n" for n in range(12)
    )
    sections, chunks = _split(text)
    assert len(chunks) > 1 and len(sections) == 12
    for n, section in enumerate(sections):
        assert section.chunk_ids
        assert all(f"Sentence {n} about" in chunks[i] for i in section.chunk_ids)


def test_the_key_stays_when_the_text_changes_and_titles_can_repeat() -> None:
    before, _ = _split("## A\n\nThe first text here.\n\n## A\n\nThe second text here.")
    after, _ = _split("## A\n\nThe first text is new.\n\n## A\n\nThe second text here.")
    assert [s.key for s in before] == [s.key for s in after]
    assert len({s.key for s in before}) == 2


def test_titles_in_code_are_text() -> None:
    sections, _ = _split("## Setup\n\n```\n## not a title\nmake up\n```\n")
    assert [s.title for s in sections] == ["Setup"]


def test_a_chunk_of_another_file_is_a_section() -> None:
    ids = [uuid4(), uuid4()]
    sections = split_chunks(
        "a.pdf", [(ids[0], "Terms\nPay in 30 days."), (ids[1], "Only one line of text.")]
    )
    assert [(s.title, s.chunk_ids) for s in sections] == [
        ("Terms", (ids[0],)),
        ("a.pdf", (ids[1],)),
    ]
