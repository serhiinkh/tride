"""Notes on files that Tride cannot edit. SQLite stands in for the parts without vectors."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

import api.services.file_note_service as file_note_service
import engine.services.ingestion_service as ingestion_service
from api.mcp_server import _format_origin, _normalise_origin
from api.routers.projects.file_out import file_out
from api.services import (
    FileNoteNotFoundError,
    FileNoteService,
    SuggestedUpdateInvalidError,
    SuggestedUpdateService,
)
from api.services.file_service import (
    FileConflictError,
    FileNameInvalidError,
    FileReplaceUnsupportedError,
)
from api.services.search_service import SearchService
from api.vectors import Hit
from engine.file_notes import MAX_FIELD_CHARS, note_text
from engine.models import DocumentMetadata, FileNote, StoreFile, SuggestedUpdate
from engine.services import IngestionService
from tests.unit.test_change_history import _patch, _upload, call_tool, env  # noqa: F401
from tests.unit.fake_vectors import FakeVectors

OLD, NEW = "The notice period is 30 days.\n", "The notice period is 60 days.\n"


@pytest.fixture
def queue(monkeypatch):
    jobs: list = []
    fake = SimpleNamespace(
        enqueue=lambda *job: jobs.append(job), enqueue_with=lambda session, *job: jobs.append(job)
    )
    monkeypatch.setattr(file_note_service, "get_queue", lambda: fake)
    monkeypatch.setattr(ingestion_service, "get_queue", lambda: fake)
    return jobs


def _pdf(env, name="contract.pdf"):  # noqa: F811
    return _upload(env, "%PDF-1.4 " + name, name=name)


def _suggest(env, file, patch=None, **kwargs):  # noqa: F811
    return SuggestedUpdateService(env.session).create(
        project_id=env.project,
        target_file_id=file.id,
        title="Extend the notice period",
        patch=_patch(OLD, NEW) if patch is None else patch,
        reason="Signed on 3 May.",
        **kwargs,
    )


def _apply(env, suggestion):  # noqa: F811
    return SuggestedUpdateService(env.session).apply(
        project_id=env.project, suggested_update_id=suggestion.id, actor=env.alex
    )


def test_applying_a_suggestion_for_a_pdf_adds_a_note(env, queue) -> None:  # noqa: F811
    file = _pdf(env)

    applied = _apply(env, _suggest(env, file))

    assert (applied.status, applied.added_as_note) == ("resolved", True)
    [note] = FileNoteService(env.session).list(env.project, file.id)
    assert (note.old_text, note.new_text) == (OLD.strip(), NEW.strip())
    assert (note.reason, note.created_by_name) == ("Signed on 3 May.", "Alex")
    assert note.file_changed_since is False
    assert queue == [("index_file_notes_job", {"file_id": str(file.id)})]
    change = env.changes()[-1]
    assert (change.action, change.actor_name) == ("suggestion_noted", "Alex")
    # The file itself is untouched.
    assert env.files.get(env.project, file.id).sha256 == file.sha256


def test_a_queue_problem_does_not_undo_the_decision(env, monkeypatch) -> None:  # noqa: F811
    def broken():
        raise ConnectionError

    monkeypatch.setattr(file_note_service, "get_queue", broken)
    file = _pdf(env)

    assert _apply(env, _suggest(env, file)).status == "resolved"
    assert len(FileNoteService(env.session).list(env.project, file.id)) == 1


def test_a_suggestion_without_text_cannot_become_a_note(env, queue) -> None:  # noqa: F811
    suggestion = _suggest(env, _pdf(env), patch="please fix the date")

    with pytest.raises(SuggestedUpdateInvalidError, match="no text"):
        _apply(env, suggestion)
    env.session.rollback()
    assert env.session.get(SuggestedUpdate, suggestion.id).status == "open"


def test_a_note_can_be_removed_and_that_is_recorded(env, queue) -> None:  # noqa: F811
    file, other = _pdf(env), _pdf(env, "other.pdf")
    _apply(env, _suggest(env, file))
    notes = FileNoteService(env.session)
    [note] = notes.list(env.project, file.id)

    # It has to be a note of that file and project.
    for project, file_id in ((env.project, other.id), (uuid4(), file.id)):
        with pytest.raises(FileNoteNotFoundError):
            notes.remove(project, file_id, note.id, actor=env.sam)
    notes.remove(env.project, file.id, note.id, actor=env.sam, reason="Renewed.")

    assert notes.list(env.project, file.id) == []
    change = env.changes()[-1]
    assert (change.action, change.reason) == ("note_removed", "Renewed.")
    assert change.details == {"title": "Extend the notice period"}


def test_an_agent_is_told_that_the_file_got_a_note(env, queue, call_tool) -> None:  # noqa: F811
    file = _pdf(env)
    suggestion = _suggest(env, file)

    result, text = call_tool("apply_suggested_update", suggested_update_id=str(suggestion.id))
    assert result["added_as_note"] is True
    assert "as a note" in text and "did not change" in text

    [text] = FileNoteService(env.session).texts(env.project, [file.id])[file.id]
    assert text.startswith("Note added to contract.pdf on ")
    assert "Text in the file: The notice period is 30 days." in text
    assert "Correct text: The notice period is 60 days." in text


def test_a_note_says_when_the_file_changed_since(env, queue) -> None:  # noqa: F811
    file = _pdf(env)
    _apply(env, _suggest(env, file))
    note = env.session.query(FileNote).one()

    current = note_text(note, filename="c.pdf", file_sha256=file.sha256)
    later = note_text(note, filename="c.pdf", file_sha256="0" * 64)
    assert "the note is newer" in current and "may already be right" not in current
    assert "the note is newer" not in later and "may already be right" in later


def _replace(env, file, content="%PDF-1.4 new", name="new.PDF"):  # noqa: F811
    return env.files.replace(
        project_id=env.project,
        file_id=file.id,
        filename=name,
        mime_type="application/pdf",
        data=content.encode(),
        actor=env.sam,
        reason="Signed version.",
    )


def test_a_new_version_takes_the_place_of_the_file_and_its_notes(env, queue, call_tool) -> None:  # noqa: F811
    file, other = _pdf(env), _pdf(env, "other.pdf")
    _apply(env, _suggest(env, file))
    _apply(env, _suggest(env, other))
    before = env.session.query(StoreFile).filter_by(file_id=file.id).one().id

    replaced = _replace(env, file)

    assert (replaced.id, replaced.filename) == (file.id, "contract.pdf")
    assert replaced.sha256 != file.sha256
    assert env.files.read(env.project, file.id)[0] == b"%PDF-1.4 new"
    attachment = env.session.query(StoreFile).filter_by(file_id=file.id).one()
    assert (attachment.id != before, attachment.status) == (True, "in_progress")
    notes = FileNoteService(env.session)
    assert notes.list(env.project, file.id) == []
    assert len(notes.list(env.project, other.id)) == 1
    new_version, removed = env.changes()[-2:]
    assert (new_version.action, new_version.reason) == ("replaced", "Signed version.")
    assert (new_version.before_sha256, new_version.after_sha256) == (file.sha256, replaced.sha256)
    assert (removed.action, removed.details["file_changed"]) == ("note_removed", True)

    _, text = call_tool("list_changes")
    assert "note removed" in text and "(Extend the notice period). The file changed" in text


def test_only_a_new_version_of_the_same_kind_can_replace_a_file(env, queue) -> None:  # noqa: F811
    file = _pdf(env)
    with pytest.raises(FileNameInvalidError, match="Choose a .pdf file"):
        _replace(env, file, name="new.docx")
    env.session.rollback()
    with pytest.raises(FileConflictError, match="same version"):
        _replace(env, file, content="%PDF-1.4 contract.pdf")
    env.session.rollback()
    with pytest.raises(FileReplaceUnsupportedError):
        _replace(env, _upload(env, "text", name="a.md"), name="a.md")


def test_long_notes_are_shortened_for_agents(env, queue) -> None:  # noqa: F811
    file = _pdf(env)
    _apply(env, _suggest(env, file, patch="+" + "x" * 50_000))

    [text] = FileNoteService(env.session).texts(env.project, [file.id])[file.id]
    assert len(text) < MAX_FIELD_CHARS + 500


def test_contradicting_notes_say_which_one_is_newest(env, queue) -> None:  # noqa: F811
    file = _pdf(env)
    for days in (50, 70):
        _apply(env, _suggest(env, file, patch=f"+The notice period is {days} days."))
    old, _ = env.session.query(FileNote).order_by(FileNote.created_at).all()
    old.created_at -= timedelta(minutes=1)
    env.session.commit()

    newest, older = FileNoteService(env.session).texts(env.project, [file.id])[file.id]

    assert "70 days" in newest and "note 1 of 2 on this file, the newest" in newest
    assert "50 days" in older and "note 2 of 2 on this file, an older one" in older
    # Agents recognise a note by how it starts.
    assert older.startswith("Note added to contract.pdf on ")


# --- Search ---


def _chunk(store_file, **kwargs):
    values = {"id": uuid4(), "file_note_id": uuid4(), "content": "note", "embedding": None}
    return SimpleNamespace(store_file_id=store_file, **{**values, **kwargs})


def _hit(store_file, score):
    return Hit(uuid4(), store_file, uuid4(), uuid4(), "text", 1, score, 1, 1)


def _with_notes(hits, notes):
    service = SearchService.__new__(SearchService)
    service._chunks = SimpleNamespace(
        list_notes=lambda ids: [note for note in notes if note.store_file_id in ids]
    )
    return service._with_notes(hits)


def test_a_result_brings_the_notes_of_its_file() -> None:
    a, b = uuid4(), uuid4()
    hits = [_hit(a, 3), _hit(b, 2), _hit(a, 1)]
    note = _chunk(a)

    found = _with_notes(hits, [note, _chunk(uuid4())])

    assert [hit.chunk_id for hit in found] == [
        hits[0].chunk_id, note.id, hits[1].chunk_id, hits[2].chunk_id,
    ]  # fmt: skip
    assert found[1].file_id == hits[0].file_id


def test_search_says_which_note_is_newest_also_for_a_found_one() -> None:
    a = uuid4()
    found = _hit(a, 2)
    old = _chunk(a, id=found.chunk_id, content="Note\n50 dollars")
    new = _chunk(a, content="Note\n70 dollars")

    hits = _with_notes([_hit(a, 3), found], [old, new])
    text, first, attached = hits

    assert text.content == "text"
    assert "note 1 of 2" in first.content and "70 dollars" in first.content
    assert "note 2 of 2" in attached.content and "50 dollars" in attached.content


def test_a_note_that_was_found_is_not_repeated() -> None:
    a = uuid4()
    hits = [_hit(a, 3), _hit(a, 2)]

    assert _with_notes(hits, [_chunk(a, id=hits[1].chunk_id, content="text")]) == hits
    assert _with_notes([], []) == []


# --- Indexing ---


class _Chunks:
    def __init__(self):
        self.rows = []

    def list_notes(self, store_file_ids):
        return [row for row in self.rows if row.store_file_id in store_file_ids]

    def count_by_store_file(self, store_file_id):
        return len(self.rows)

    def next_ordinal(self, store_file_id):
        return 7 + len(self.rows)

    def add_and_flush(self, chunk):
        chunk.id = uuid4()
        self.rows.append(chunk)


def _ingestion(env, monkeypatch, embed):  # noqa: F811
    monkeypatch.setattr(
        ingestion_service, "get_embedding_provider", lambda vectors: SimpleNamespace(embed=embed)
    )
    service = IngestionService(env.session)
    service._chunks, service._vectors = _Chunks(), FakeVectors()
    return service


def test_notes_become_chunks_once_the_file_was_parsed(env, queue, monkeypatch) -> None:  # noqa: F811
    file = _pdf(env)
    _apply(env, _suggest(env, file))
    service = _ingestion(env, monkeypatch, lambda texts: [[0.5] for _ in texts])

    service.index_file_notes(file.id)
    assert service._chunks.rows == []

    env.session.query(StoreFile).one().pending_chunk_count = 0
    env.session.commit()
    service.index_file_notes(file.id)
    service.index_file_notes(file.id)

    [chunk] = service._chunks.rows
    assert chunk.content.startswith("Note added to contract.pdf on ")
    assert (chunk.ordinal, service._vectors.saved) == (7, {chunk.id: [0.5]})
    assert chunk.file_note_id == env.session.query(FileNote).one().id


def test_a_failed_embedding_keeps_the_file_and_is_tried_again(env, queue, monkeypatch) -> None:  # noqa: F811
    file = _pdf(env)
    _apply(env, _suggest(env, file))
    store_file = env.session.query(StoreFile).one()
    store_file.pending_chunk_count, store_file.status = 0, "completed"
    env.session.commit()
    answers = [RuntimeError("down"), [[0.5]]]

    def embed(texts):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    service = _ingestion(env, monkeypatch, embed)
    with pytest.raises(RuntimeError):
        service.index_file_notes(file.id)
    assert env.session.get(StoreFile, store_file.id).status == "completed"
    service.index_file_notes(file.id)
    assert service._vectors.saved == {chunk.id: [0.5] for chunk in service._chunks.rows}
    assert len(service._chunks.rows) == 1


def test_a_note_makes_a_photo_without_text_searchable(env, queue, monkeypatch) -> None:  # noqa: F811
    file = _pdf(env, "whiteboard.png")
    _apply(env, _suggest(env, file))
    store_file = env.session.query(StoreFile).one()
    store_file.status, store_file.error = "failed", ingestion_service.NO_TEXT_ERROR
    env.session.commit()

    _ingestion(env, monkeypatch, lambda texts: [[0.5] for _ in texts]).index_file_notes(file.id)

    env.session.refresh(store_file)
    assert (store_file.status, store_file.error) == ("completed", None)

    notes = FileNoteService(env.session)
    [note] = notes.list(env.project, file.id)
    notes.remove(env.project, file.id, note.id, actor=env.alex)
    _ingestion(env, monkeypatch, None).index_file_notes(file.id)

    env.session.refresh(store_file)
    assert (store_file.status, store_file.error) == ("failed", ingestion_service.NO_TEXT_ERROR)


def test_only_the_newest_notes_are_attached() -> None:
    a = uuid4()
    notes = [_chunk(a) for _ in range(8)]

    found = _with_notes([_hit(a, 1)], notes)

    assert [hit.chunk_id for hit in found[1:]] == [note.id for note in notes[:2:-1]]


def test_files_carry_their_number_of_notes(env, queue):  # noqa: F811
    noted, plain = _pdf(env), _pdf(env, "other.pdf")
    _apply(env, _suggest(env, noted))
    _apply(env, _suggest(env, noted))

    counts = {file.id: file.note_count for file in env.files.list(env.project)}

    assert counts == {noted.id: 2, plain.id: 0}
    assert file_out(env.files.get(env.project, noted.id)).note_count == 2


def test_results_show_when_a_file_applies_but_not_when_it_was_uploaded(env):  # noqa: F811
    policy, plain = _pdf(env), _pdf(env, "other.pdf")
    env.session.add(
        DocumentMetadata(
            file_id=policy.id,
            project_id=env.project,
            effective_at=datetime(2027, 2, 1, tzinfo=timezone.utc),
            effective_precision="day",
        )
    )
    env.session.commit()

    origins = env.files.list_file_origins(env.project, [policy.id, plain.id])

    assert origins[policy.id].dates == "valid from 2027-02-01"
    assert _format_origin(_normalise_origin(origins[policy.id])) == (
        "/contract.pdf (direct_upload, valid from 2027-02-01)"
    )
    assert origins[plain.id].dates is None

    env.files.replace(
        project_id=env.project,
        file_id=plain.id,
        filename="other.pdf",
        mime_type="application/pdf",
        data=b"%PDF-1.4 new",
        actor=env.alex,
    )
    changed = env.files.list_file_origins(env.project, [plain.id])[plain.id].dates
    assert changed.startswith("last changed 20")
