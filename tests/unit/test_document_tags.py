import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from api.services.file_service import FileService
from engine.document_tags import normalize_tags
from engine.services.summarization_service import _build_prompt, _parse_response


def test_tags_normalize_whitespace_and_deduplicate_case():
    assert normalize_tags(
        ["Meeting Notes", " planning ", "PLANNING", "", "Release   planning"]
    ) == ["Meeting notes", "Planning", "Release planning"]


def test_tags_reuse_project_vocabulary_without_adding_unrelated_tags():
    assert normalize_tags(["api design", "Research"], vocabulary=["API Design", "Finance"]) == [
        "API design",
        "Research",
    ]


def test_tag_length_is_bounded_and_invalid_values_are_ignored():
    assert normalize_tags([None, 42, "x" * 100, "X" * 100]) == ["X" + "x" * 63]


def test_tags_use_sentence_case_and_preserve_common_acronyms():
    assert normalize_tags(
        ["api design", "SQL QUERIES", "Release Planning", "CI/CD workflows", "using API and SQL"]
    ) == ["API design", "SQL queries", "Release planning", "CI/CD workflows", "Using API and SQL"]


def test_generated_topics_support_multiple_canonical_tags():
    result = _parse_response(
        json.dumps(
            {
                "summary": "The team reviewed releases and API design.",
                "label": "Meeting Notes",
                "topics": ["api design", "Release planning", "API DESIGN"],
            }
        ),
        existing_tags=["API Design"],
    )
    assert result.label == "Meeting Notes"
    assert result.topics == ["API design", "Release planning"]


def test_old_model_responses_without_topics_remain_valid():
    result = _parse_response('{"summary":"An overview.","label":"Project Documentation"}')
    assert result.label == "Project Documentation"
    assert result.topics == []


def test_prompt_recommends_reusing_project_tags():
    prompt = _build_prompt(
        filename="notes.md", folder_path="/", chunks=["A sample"], existing_tags=["API Design"]
    )
    assert "Existing project tags" in prompt
    assert '"API Design"' in prompt
    assert "2-5 relevant" in prompt
    assert "sentence case" in prompt


def test_file_listing_shows_the_kind_and_topics_but_not_the_category():
    from datetime import datetime, timezone

    project_id, file_id = uuid4(), uuid4()
    row = SimpleNamespace(
        id=file_id,
        project_id=project_id,
        folder_id=None,
        folder_path="/",
        filename="notes.md",
        mime_type="text/markdown",
        byte_size=10,
        sha256="a" * 64,
        storage_key="example",
        source_type="direct_upload",
        source_provider=None,
        external_id=None,
        created_at=datetime.now(timezone.utc),
        archived_at=None,
    )
    service = object.__new__(FileService)
    service._files = Mock()
    service._files.list_by_project.return_value = [row]
    service._store_files = Mock()
    service._public = {}
    service._file_access = Mock(public_file_ids=lambda ids: set())
    # Use a validated DTO-shaped attachment so conversion preserves its label.
    from engine.models import StoreFile

    attachment = StoreFile(
        id=uuid4(),
        project_id=project_id,
        file_id=file_id,
        store_id=uuid4(),
        status="completed",
        attributes={},
        chunking_strategy={},
        created_at=row.created_at,
        label="Meeting Notes",
    )
    service._store_files.list_by_files.return_value = {file_id: [attachment]}
    service._document_metadata = Mock()
    service._document_metadata.kinds_and_topics.return_value = {
        file_id: ("meeting_notes", ["Planning", "Marketing / sales", "CI/CD"])
    }
    service._labels = {}
    service._notes = Mock()
    service._notes.count_by_files.return_value = {}
    result = service.list(project_id)
    assert result[0].tags == ["Planning", "Marketing", "Sales", "CI/CD"]
    assert result[0].document_kind == "meeting_notes"
    assert result[0].attachments[0].label == "Meeting Notes"
    service._document_metadata.kinds_and_topics.assert_called_once_with(project_id, [file_id])
    service._document_metadata.get_by_file_id.assert_not_called()
