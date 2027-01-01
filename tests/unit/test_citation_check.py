"""Checking cited claims: finding claims and sentences, and saving the result."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.agents import citation_check
from api.agents.citation_check import check_citations, find_claims, split_passage
from api.services import chat_service
from api.services.chat_service import ChatNotFoundError, ChatService
from engine.dto import CitationDTO
from engine.providers.decisions import Decision


def _citation(content: str, name: str = "a.md") -> CitationDTO:
    return CitationDTO(
        chunk_id=uuid4(),
        file_id=uuid4(),
        store_file_id=uuid4(),
        filename=name,
        page_no=None,
        content=content,
        score=1.0,
    )


class Decider:
    """Picks the first option containing one of the words, else none."""

    max_options = 255

    def __init__(self, *words: str, error: str | None = None):
        self.words, self.error, self.calls = words, error, []

    def decide(self, input_text, questions):
        self.calls.append((input_text, questions))
        if self.error and self.error in input_text.rsplit("Claim in the answer:", 1)[1]:
            raise RuntimeError("provider down")
        return {
            name: Decision(
                next(
                    (k for k, t in q["criteria"].items() if any(w in t for w in self.words)),
                    "none",
                ),
                1.0,
            )
            for name, q in questions.items()
        }


def test_passage_sentences_are_exact_pieces():
    content = (
        "# Plan\n\nThe launch is in May. It was\nmoved from April.\n"
        "- **Budget:** 640,000 EUR. Approved.\n  1. Uses v2.5 now\n\n"
        "| Name | Role |\n| --- | --- |\n| Sam | Owner. Since May |\n"
    )
    parts = split_passage(content)

    assert parts == [
        "Plan",
        "The launch is in May.",
        "It was\nmoved from April.",
        "**Budget:** 640,000 EUR.",
        "Approved.",
        "Uses v2.5 now",
        "Name | Role",
        "Sam | Owner. Since May",
    ]
    assert all(part in content for part in parts)


def test_claims_keep_their_marker_numbers_and_skip_code():
    answer = (
        "Launch is in May [1]. Sam owns it [2], and the budget is set [1][3].\n"
        "```\nitems[1]\n```\n- **Uses** `rows[2]` daily. [2]\nNo source here."
    )
    claims = find_claims(answer, 3)

    assert [(c.text, c.refs) for c in claims] == [
        ("Launch is in May.", (0,)),
        ("Sam owns it, and the budget is set.", (1, 0, 2)),
        ("Uses `rows[2]` daily.", (1,)),
    ]
    assert [c.markers for c in claims] == [((0, (0,)),), ((1, (1,)), (2, (0, 2))), ((3, (1,)),)]


def test_supported_claim_gets_a_quote_from_each_source():
    citations = [_citation("Launch is in May. Other."), _citation("Sam is the owner. More.")]
    checked = check_citations(
        Decider("May", "owner"),
        project_id=uuid4(),
        question="When?",
        answer="Sam launches it in May [1][2].",
        citations=citations,
    )

    assert [[c.model_dump() for c in x.checks] for x in checked] == [
        [{"marker": 0, "supported": True, "quote": "Launch is in May."}],
        [{"marker": 0, "supported": True, "quote": "Sam is the owner."}],
    ]
    assert citations[0].checks is None


def test_unsupported_and_failed_claims_differ():
    checked = check_citations(
        Decider(error="broken"),
        project_id=uuid4(),
        question="When?",
        answer="Launch is in June [1].\nThis one is broken [1].",
        citations=[_citation("Launch is in May.")],
    )

    # The failed claim has no verdict, so nothing is shown for it.
    assert [(c.marker, c.supported, c.quote) for c in checked[0].checks] == [(0, False, None)]


def test_slow_checks_are_left_out(monkeypatch):
    monkeypatch.setattr(citation_check, "TIMEOUT_SECONDS", 0)
    checked = check_citations(
        Decider("May"),
        project_id=uuid4(),
        question="",
        answer="In May [1].",
        citations=[_citation("Launch is in May.")],
    )
    assert checked[0].checks is not None


def _service(monkeypatch, decider, **changes):
    chat_id, now = uuid4(), datetime.now(timezone.utc)
    base = {"chat_id": chat_id, "tool_events": None, "created_at": now}
    answer = {
        "id": uuid4(),
        "role": "assistant",
        "content": "In May [1].",
        "status": "completed",
        "citations": [_citation("Launch is in May.").model_dump(mode="json")],
    }
    rows = [
        SimpleNamespace(
            **base, id=uuid4(), role="user", content="When?", status="completed", citations=None
        ),
        SimpleNamespace(**{**base, **answer, **changes}),
    ]
    svc = ChatService.__new__(ChatService)
    log: list[str] = []
    svc._session = SimpleNamespace(
        commit=lambda: log.append("commit"), rollback=lambda: log.append("rollback")
    )
    svc._load_owned = lambda *args: None
    svc._readable = lambda project_id, messages: messages
    svc._messages = SimpleNamespace(
        list_by_chat=lambda _: rows, lock=lambda *_: rows[1] if len(rows) > 1 else None
    )
    monkeypatch.setattr(chat_service, "get_decision_provider", lambda: decider)
    ids = {"project_id": uuid4(), "chat_id": chat_id, "requester_user_id": uuid4()}
    return svc, rows, log, ids


def test_result_is_saved_once(monkeypatch):
    decider = Decider("May")
    svc, rows, log, ids = _service(monkeypatch, decider)

    first = svc.check_citations(**ids, message_id=rows[1].id)
    again = svc.check_citations(**ids, message_id=rows[1].id)

    assert first.citations[0].checks[0].quote == "Launch is in May."
    assert again == first
    assert len(decider.calls) == 1
    assert "When?" in decider.calls[0][0]
    # The connection is free during the model call.
    assert log == ["rollback", "commit"]


@pytest.mark.parametrize("changes", [{"status": "stopped"}, {"citations": None}])
def test_nothing_to_check(monkeypatch, changes):
    decider = Decider("May")
    svc, rows, log, ids = _service(monkeypatch, decider, **changes)
    svc.check_citations(**ids, message_id=rows[1].id)
    assert (decider.calls, log) == ([], [])


def test_without_a_decision_model_the_answer_is_unchanged(monkeypatch):
    svc, rows, log, ids = _service(monkeypatch, None)
    assert svc.check_citations(**ids, message_id=rows[1].id).citations[0].checks is None
    assert log == []


def test_answer_replaced_during_the_check(monkeypatch):
    svc, rows, log, ids = _service(monkeypatch, Decider("May"))
    message_id = rows[1].id
    svc._messages.lock = lambda *_: None
    with pytest.raises(ChatNotFoundError):
        svc.check_citations(**ids, message_id=message_id)
    assert "commit" not in log


def test_follow_ups_do_not_inherit_checks(monkeypatch):
    svc, rows, _, ids = _service(monkeypatch, Decider("May"))
    svc.check_citations(**ids, message_id=rows[1].id)
    assert rows[1].citations[0]["checks"]
    assert chat_service._carried_citations(rows)[0].checks is None
