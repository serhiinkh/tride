from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.services import file_text_service
from api.services.file_service import FileNotFoundError as ProjectFileNotFoundError
from api.services.file_text_service import (
    MAX_PART_CHARS,
    FileTextService,
    FileTextUnavailableError,
    _join,
)

PROJECT_ID = uuid4()


def _service(filename, *, stored=None, attachments=(), archived=False):
    """`attachments` are (status, year, chunk texts)."""
    file = SimpleNamespace(id=uuid4(), filename=filename, storage_key="key")
    rows = [
        SimpleNamespace(id=n, status=status, created_at=datetime(year, 1, 1, tzinfo=UTC))
        for n, (status, year, _) in enumerate(attachments)
    ]

    def get(project_id, file_id, *, active_only=False):
        assert active_only
        return file if project_id == PROJECT_ID and not archived else None

    def stored_bytes(key):
        if stored is None:
            raise FileNotFoundError(key)
        return stored

    service = FileTextService.__new__(FileTextService)
    service._files = SimpleNamespace(get=get)
    service._store_files = SimpleNamespace(list_by_file=lambda project_id, file_id: rows)
    service._chunks = SimpleNamespace(list_contents=lambda id: list(attachments[id][2]))
    service._storage = SimpleNamespace(get=stored_bytes)
    return service


def test_markdown_is_returned_as_it_is():
    text = "---\ntitle: Plan\n---\n# Plan\n\n### May\n"
    part = _service("Plan.MD", stored=text.encode()).read(PROJECT_ID, uuid4())

    assert part.content == text
    assert (part.extracted, part.next_offset, part.total_chars) == (False, None, len(text))


@pytest.mark.parametrize("stored", [None, b"\xff\xfe\x00"])
def test_other_files_and_unreadable_text_use_the_extracted_text(stored):
    chunks = [("completed", 2026, ["Plan\nWe start in May."])]
    for name in ("Plan.docx", "plan.txt"):
        part = _service(name, stored=stored, attachments=chunks).read(PROJECT_ID, uuid4())
        assert (part.content, part.extracted) == ("Plan\nWe start in May.", True)


def test_the_latest_completed_attachment_is_used():
    service = _service(
        "a.pdf",
        attachments=[
            ("completed", 2024, ["old"]),
            ("completed", 2025, ["new"]),
            ("in_progress", 2026, ["half"]),
        ],
    )
    assert service.read(PROJECT_ID, uuid4()).content == "new"


def test_repeated_titles_and_column_names_are_left_out():
    head = "Plan\nCosts\n| Item | Cost |\n| --- | --- |\n"
    assert _join([head + "| A | 1 |", head + "| B | 2 |", "Plan\nRisks\nLate parts."]) == (
        head + "| A | 1 |\n| B | 2 |\n\nRisks\nLate parts."
    )


def test_parts_put_together_are_the_whole_text(monkeypatch):
    monkeypatch.setattr(file_text_service, "MAX_PART_CHARS", 100)
    text = "\n\n".join(f"Paragraph {n} " + "word " * (n % 7) for n in range(60)) + "x" * 350
    service = _service("a.md", stored=text.encode())

    parts, offset = [], 0
    while offset is not None:
        part = service.read(PROJECT_ID, uuid4(), offset=offset)
        assert 0 < len(part.content) <= 100
        parts.append(part.content)
        offset = part.next_offset

    assert "".join(parts) == text
    assert parts[0].endswith("\n\n")
    assert MAX_PART_CHARS > 100


def test_clear_errors():
    with pytest.raises(ProjectFileNotFoundError):
        _service("a.md", stored=b"text").read(uuid4(), uuid4())
    with pytest.raises(ProjectFileNotFoundError):
        _service("a.md", stored=b"text", archived=True).read(PROJECT_ID, uuid4())
    for offset in (-1, 4):
        with pytest.raises(FileTextUnavailableError, match="from 0 to 3"):
            _service("a.md", stored=b"text").read(PROJECT_ID, uuid4(), offset=offset)
    with pytest.raises(FileTextUnavailableError, match="still being processed or failed"):
        _service("a.pdf", attachments=[("failed", 2026, [])]).read(PROJECT_ID, uuid4())
    with pytest.raises(FileTextUnavailableError, match="no readable text"):
        _service("a.pdf", attachments=[("completed", 2026, [])]).read(PROJECT_ID, uuid4())
    assert _service("a.md", stored=b"").read(PROJECT_ID, uuid4()).content == ""
