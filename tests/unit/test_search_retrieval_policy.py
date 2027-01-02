from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from api.services import search_service
from api.services.search_service import (
    SearchService,
    _adaptive_candidates_per_ranker,
    _select_diverse_hits,
)
from api.vectors import Hit
from engine.vectors import VectorSet
from tests.unit.fake_vectors import FakeVectors


@pytest.mark.parametrize(
    ("eligible_count", "top_k", "expected"),
    [
        (0, 5, 0),
        (125, 5, 125),
        (200, 5, 200),
        (1_000, 7, 280),
        (10_000, 3, 120),
        (10_000, 20, 500),
        (300, 20, 300),
    ],
)
def test_adaptive_candidates_per_ranker(eligible_count: int, top_k: int, expected: int) -> None:
    assert _adaptive_candidates_per_ranker(eligible_count, top_k) == expected


def test_diversity_prefers_at_most_two_hits_per_file_when_alternatives_exist() -> None:
    file_a = uuid4()
    hits = [
        _hit(file_id=file_a, score=10),
        _hit(file_id=file_a, score=9),
        _hit(file_id=file_a, score=8),
        _hit(file_id=uuid4(), score=7),
        _hit(file_id=uuid4(), score=6),
    ]

    selected = _select_diverse_hits(hits, top_k=4, max_results_per_file=2)

    assert [h.score for h in selected] == [10, 9, 7, 6]
    assert sum(1 for h in selected if h.file_id == file_a) == 2


def test_diversity_backfills_same_file_hits_when_alternatives_are_insufficient() -> None:
    file_a = uuid4()
    hits = [
        _hit(file_id=file_a, score=10),
        _hit(file_id=file_a, score=9),
        _hit(file_id=file_a, score=8),
        _hit(file_id=file_a, score=7),
        _hit(file_id=uuid4(), score=6),
    ]

    selected = _select_diverse_hits(hits, top_k=4, max_results_per_file=2)

    assert [h.score for h in selected] == [10, 9, 8, 6]
    assert sum(1 for h in selected if h.file_id == file_a) == 3


def test_search_service_passes_adaptive_candidate_depth_to_vector_store() -> None:
    project_id = uuid4()
    store_id = uuid4()
    vector_store = FakeVectorStore(
        eligible_count=1_000,
        hits=[_hit(file_id=uuid4(), score=10 - index) for index in range(12)],
    )
    service = _search_service(
        store_id=store_id,
        vector_store=vector_store,
    )

    hits = service.search(
        project_id=project_id,
        store_id=store_id,
        query="recall limits",
        top_k=7,
    )

    assert len(hits) == 7
    assert vector_store.count_calls == [
        {"project_id": project_id, "store_ids": [store_id], "filter": None, "file_ids": None}
    ]
    assert vector_store.search_calls[0]["top_k"] == 280
    assert vector_store.search_calls[0]["candidates_per_ranker"] == 280


def test_search_service_passes_file_scope_to_vector_store() -> None:
    project_id = uuid4()
    store_id = uuid4()
    file_id = uuid4()
    vector_store = FakeVectorStore(
        eligible_count=1,
        hits=[_hit(file_id=file_id, score=1)],
    )
    service = _search_service(
        store_id=store_id,
        vector_store=vector_store,
    )

    hits = service.search(
        project_id=project_id,
        store_id=store_id,
        query="recall limits",
        top_k=1,
        file_ids=[file_id],
    )

    assert len(hits) == 1
    assert vector_store.count_calls[0]["file_ids"] == [file_id]
    assert vector_store.search_calls[0]["file_ids"] == [file_id]


class FakeEmbeddingProvider:
    def embed(self, texts: list[str]) -> list[list[float]]:
        assert texts == ["recall limits"]
        return [[0.1, 0.2, 0.3]]


class FakeStores:
    def __init__(self, store_id: UUID) -> None:
        self._store_id = store_id

    def find_by_project_and_id(self, project_id: UUID, store_id: UUID) -> Any:
        return SimpleNamespace(id=store_id) if store_id == self._store_id else None


class FakeVectorStore:
    def __init__(self, *, eligible_count: int, hits: list[Hit]) -> None:
        self._eligible_count = eligible_count
        self._hits = hits
        self.count_calls: list[dict[str, Any]] = []
        self.search_calls: list[dict[str, Any]] = []

    def count_eligible_chunks(
        self,
        session: object,
        *,
        project_id: UUID,
        store_ids: list[UUID],
        vectors: VectorSet,
        filter: dict[str, Any] | None = None,
        file_ids: list[UUID] | None = None,
    ) -> int:
        self.count_calls.append(
            {
                "project_id": project_id,
                "store_ids": store_ids,
                "filter": filter,
                "file_ids": file_ids,
            }
        )
        return self._eligible_count

    def search(self, session: object, **kwargs: Any) -> list[Hit]:
        self.search_calls.append(kwargs)
        return self._hits[: kwargs["top_k"]]


@pytest.fixture(autouse=True)
def embedding(monkeypatch):
    monkeypatch.setattr(
        search_service, "get_embedding_provider", lambda vectors: FakeEmbeddingProvider()
    )


def _search_service(*, store_id: UUID, vector_store: FakeVectorStore) -> SearchService:
    service = SearchService.__new__(SearchService)
    service._session = object()
    service._stores = FakeStores(store_id)
    service._vectors, service._used = FakeVectors(size=3), None
    service._llm = None
    service._query_embeddings = {}
    service._vector_store = vector_store
    service._chunks = SimpleNamespace(list_notes=lambda store_file_ids: [])
    return service


def _hit(*, file_id: UUID, score: float) -> Hit:
    return Hit(
        chunk_id=uuid4(),
        store_file_id=uuid4(),
        store_id=uuid4(),
        file_id=file_id,
        content="chunk",
        page_no=None,
        score=score,
        vector_rank=None,
        lexical_rank=None,
    )
