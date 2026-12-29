from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID, uuid4

from sqlalchemy.dialects import postgresql

from api.vectors.pgvector_store import PgVectorStore

LOW, HIGH = UUID(int=1), UUID(int=2)


def test_best_score_comes_first_and_unmatched_passages_are_left_out() -> None:
    unmatched, best = uuid4(), uuid4()
    session = FakeSession([_row(HIGH, -1.5), _row(unmatched, 0.0), _row(best, -4.0)])

    assert _search(session) == [best, HIGH]


def test_equal_scores_keep_a_fixed_order() -> None:
    assert _search(FakeSession([_row(HIGH, -2.0), _row(LOW, -2.0)])) == [LOW, HIGH]


def test_search_is_limited_to_the_project_and_visible_files() -> None:
    project_id = uuid4()
    session = FakeSession([])

    _search(session, project_id=project_id)

    sql, params = session.statements[1]
    assert "chunks.project_id =" in sql
    assert "files.archived_at IS NULL" in sql
    values = list(params.values())
    assert project_id in values
    assert "travel budget" in values
    assert "ix_chunks_content_bm25" in values


def test_planner_setting_is_restored_for_the_vector_search() -> None:
    session = FakeSession([])

    _search(session)

    first, last = session.statements[0][1], session.statements[-1][1]
    assert {"enable_sort", "off"} <= set(first.values())
    assert {"enable_sort", "on"} <= set(last.values())


def _search(session: FakeSession, project_id: UUID | None = None) -> list[UUID]:
    return PgVectorStore()._bm25_ids(
        session,
        project_id=project_id or uuid4(),
        store_ids=[uuid4()],
        query_text="travel budget",
        attr_clause=None,
        file_ids=None,
        limit=50,
    )


def _row(chunk_id: UUID, score: float) -> SimpleNamespace:
    return SimpleNamespace(id=chunk_id, score=score)


class FakeSession:
    def __init__(self, rows: list[SimpleNamespace]) -> None:
        self.rows = rows
        self.statements: list[tuple[str, dict]] = []

    def execute(self, statement, **_):
        compiled = statement.compile(dialect=postgresql.dialect())
        self.statements.append((str(compiled), compiled.params))
        return SimpleNamespace(all=lambda: self.rows)
