"""What a card may say."""

from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from engine.cards import CardDraft


def _draft(**values) -> CardDraft:
    return CardDraft(
        **{
            "source": "jira",
            "external_id": "1",
            "kind": "ticket",
            "title": "T",
            "summary": "",
            **values,
        }
    )


def test_only_documents_have_a_file() -> None:
    _draft()
    _draft(kind="document", file_id=uuid4())
    with pytest.raises(ValidationError):
        _draft(file_id=uuid4())
    with pytest.raises(ValidationError):
        _draft(kind="document")


def test_unknown_kinds_are_refused() -> None:
    with pytest.raises(ValidationError):
        _draft(kind="decision")
    with pytest.raises(ValidationError):
        _draft(connections=[{"to_card_id": uuid4(), "kind": "likes", "found_by": "model"}])
