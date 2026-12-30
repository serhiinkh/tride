"""Cards without a graph database, which is the normal case."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from engine import graph
from engine.cards import CardDraft
from engine.config import get_settings
from engine.services import card_service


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


def test_without_a_graph_database_nothing_is_queued_or_written(monkeypatch) -> None:
    monkeypatch.setenv("GRAPH_URL", "")
    get_settings.cache_clear()
    graph.get_graph.cache_clear()
    try:
        assert graph.get_graph() is None
        monkeypatch.setattr(card_service, "get_queue", lambda: pytest.fail("a job was queued"))
        service = card_service.CardService(SimpleNamespace())
        service._update_graph(uuid4())
        service.write_to_graph(uuid4())
        service.rebuild_graph(uuid4())
    finally:
        get_settings.cache_clear()
        graph.get_graph.cache_clear()
