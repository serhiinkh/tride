from __future__ import annotations

from engine.document_kinds import DOCUMENT_KINDS, normalize_kind
from engine.services.summarization_service import (
    _SYSTEM_PROMPT,
    _build_prompt,
    _infer_datetime_from_text,
    _parse_response,
)


def test_parse_response_accepts_generic_document_metadata() -> None:
    parsed = _parse_response(
        """
        {
          "summary": "Standup reviewed deployment status and remaining blockers.",
          "label": "Meeting Notes",
          "document_kind": "meeting_notes",
          "artifact_role": "transcript",
          "event_at": "2026-06-03T12:12:00-03:00",
          "effective_at": null,
          "entities": ["FieldSense", "Rahul Sahu"],
          "topics": ["deployment", "charts"],
          "status_signals": ["blocked"],
          "confidence": 0.9
        }
        """
    )

    assert parsed.document_kind == "meeting_notes"
    assert parsed.artifact_role == "transcript"
    assert parsed.event_at is not None
    assert parsed.event_at.isoformat() == "2026-06-03T12:12:00-03:00"
    assert parsed.entities == ["FieldSense", "Rahul Sahu"]
    assert parsed.topics == ["Deployment", "Charts"]
    assert parsed.status_signals == ["blocked"]
    assert parsed.confidence == 0.9


def test_parse_response_keeps_summary_label_backward_compatibility() -> None:
    parsed = _parse_response('{"summary": "Project overview.", "label": "Project Docs"}')

    assert parsed.summary == "Project overview."
    assert parsed.label == "Project Docs"
    assert parsed.document_kind is None
    assert parsed.event_at is None


def test_infer_datetime_from_filename_with_gmt_offset() -> None:
    parsed = _infer_datetime_from_text(
        "FieldSense - Standup meeting - 2026_06_03 12:12 GMT-03:00 - Notes.docx"
    )

    assert parsed is not None
    assert parsed.isoformat() == "2026-06-03T12:12:00-03:00"


def test_kinds_outside_the_list_become_unknown() -> None:
    assert normalize_kind("Meeting Notes") == "meeting_notes"
    assert normalize_kind("incident-report") == "incident"
    assert normalize_kind("decision_record") == "decision"
    assert normalize_kind("something new") == "unknown"
    assert normalize_kind("") is None and normalize_kind(None) is None


def test_labeling_prompt_offers_every_kind() -> None:
    prompt = _build_prompt(filename="a.md", folder_path="/", chunks=["text"])
    for kind in DOCUMENT_KINDS:
        assert kind in _SYSTEM_PROMPT and kind in prompt, kind


def test_a_markdown_summary_may_contain_real_line_breaks():
    raw = '{"summary": "Prices.\n\n- **Team:** 20 USD.\\n- **Tax:** Extra.", "label": "Prices"}'

    assert _parse_response(raw).summary == "Prices.\n\n- **Team:** 20 USD.\n- **Tax:** Extra."
