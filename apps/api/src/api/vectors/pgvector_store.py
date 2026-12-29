"""pgvector-backed VectorStore.

Hybrid retrieval via Reciprocal Rank Fusion (RRF):
  - Vector ranker: cosine distance via `embedding <=> :qvec` (HNSW index)
  - Lexical ranker: BM25 over `content`, matching any query word (pg_textsearch index)

Each ranker returns N candidates per store. Fuse:
    rrf(c) = Σ 1 / (k + rank_in_ranker)
across rankers where the chunk appears. No score normalization needed.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Double, Uuid, case, cast, column, func, select, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from api.filters.compiler import compile_filter
from api.vectors.base import Hit
from engine.models import Chunk, File, StoreFile
from engine.readers import JOINS_FILE

# The query must name the index, because it is text sent as a parameter.
_BM25_INDEX = "ix_chunks_content_bm25"

# Older versions of pgvector do not have this setting.
_KEEP_SCANNING = text(
    "SELECT set_config('hnsw.iterative_scan', 'strict_order', true) FROM pg_extension "
    "WHERE extname = 'vector' AND string_to_array(extversion, '.')::int[] >= '{0,8}'"
)


class PgVectorStore:
    def count_eligible_chunks(
        self,
        session: Session,
        *,
        project_id: UUID,
        store_ids: list[UUID],
        filter: dict[str, Any] | None = None,
        file_ids: list[UUID] | None = None,
    ) -> int:
        if not store_ids:
            return 0

        attr_clause = compile_filter(filter, StoreFile.attributes) if filter else None
        query = (
            select(func.count(Chunk.id))
            .join(StoreFile, StoreFile.id == Chunk.store_file_id)
            .join(File, File.id == StoreFile.file_id)
            .where(
                Chunk.project_id == project_id,
                Chunk.store_id.in_(store_ids),
                Chunk.embedding.is_not(None),
                StoreFile.status == "completed",
                File.archived_at.is_(None),
            )
        )
        if attr_clause is not None:
            query = query.where(attr_clause)
        if file_ids is not None:
            if not file_ids:
                return 0
            query = query.where(StoreFile.file_id.in_(file_ids))
        return int(session.execute(query, execution_options={JOINS_FILE: True}).scalar_one())

    def search(
        self,
        session: Session,
        *,
        project_id: UUID,
        store_ids: list[UUID],
        query_text: str,
        query_embedding: list[float],
        top_k: int = 5,
        score_threshold: float = 0.0,
        filter: dict[str, Any] | None = None,
        file_ids: list[UUID] | None = None,
        candidates_per_ranker: int = 50,
        rrf_k: int = 60,
    ) -> list[Hit]:
        if not store_ids:
            return []
        if file_ids is not None and not file_ids:
            return []

        attr_clause = compile_filter(filter, StoreFile.attributes) if filter else None

        # ---- vector ranker ----
        vec_q = (
            select(
                Chunk.id.label("chunk_id"),
                func.row_number()
                .over(order_by=Chunk.embedding.cosine_distance(query_embedding))
                .label("rank"),
            )
            .join(StoreFile, StoreFile.id == Chunk.store_file_id)
            .join(File, File.id == StoreFile.file_id)
            .where(
                Chunk.project_id == project_id,
                Chunk.store_id.in_(store_ids),
                Chunk.embedding.is_not(None),
                StoreFile.status == "completed",
                File.archived_at.is_(None),
            )
            .order_by(Chunk.embedding.cosine_distance(query_embedding))
            .limit(candidates_per_ranker)
        )
        if attr_clause is not None:
            vec_q = vec_q.where(attr_clause)
        if file_ids is not None:
            vec_q = vec_q.where(StoreFile.file_id.in_(file_ids))
        vec_subq = vec_q.subquery("vec")

        # ---- lexical ranker ----
        lexical_ids = self._bm25_ids(
            session,
            project_id=project_id,
            store_ids=store_ids,
            query_text=query_text,
            attr_clause=attr_clause,
            file_ids=file_ids,
            limit=candidates_per_ranker,
        )
        lex_subq = (
            func.unnest(cast(lexical_ids, ARRAY(Uuid)))
            .table_valued(column("chunk_id", Uuid), with_ordinality="rank", name="lex")
            .render_derived()
        )

        # ---- RRF fusion via FULL OUTER JOIN ----
        k = float(rrf_k)
        chunk_id_col = func.coalesce(vec_subq.c.chunk_id, lex_subq.c.chunk_id).label("chunk_id")
        vec_contrib = case((vec_subq.c.rank.is_not(None), 1.0 / (k + vec_subq.c.rank)), else_=0.0)
        lex_contrib = case((lex_subq.c.rank.is_not(None), 1.0 / (k + lex_subq.c.rank)), else_=0.0)
        score_col = (vec_contrib + lex_contrib).label("score")

        fused = (
            select(
                chunk_id_col,
                vec_subq.c.rank.label("vector_rank"),
                lex_subq.c.rank.label("lexical_rank"),
                score_col,
            )
            .select_from(
                vec_subq.join(lex_subq, vec_subq.c.chunk_id == lex_subq.c.chunk_id, full=True)
            )
            .where(score_col >= score_threshold)
            .order_by(score_col.desc())
            .limit(top_k)
            .subquery("fused")
        )

        # The vector index gives a fixed number of results before files are filtered out. Let it
        # go on until enough are left, where the index is used at all.
        session.execute(_KEEP_SCANNING)

        # ---- enrich with chunk + file data ----
        rows = session.execute(
            select(
                Chunk.id,
                Chunk.store_file_id,
                Chunk.store_id,
                StoreFile.file_id,
                Chunk.content,
                Chunk.page_no,
                fused.c.score,
                fused.c.vector_rank,
                fused.c.lexical_rank,
            )
            .join(fused, fused.c.chunk_id == Chunk.id)
            .join(StoreFile, StoreFile.id == Chunk.store_file_id)
            .join(File, File.id == StoreFile.file_id)
            .order_by(fused.c.score.desc()),
            execution_options={JOINS_FILE: True},
        ).all()

        return [
            Hit(
                chunk_id=r[0],
                store_file_id=r[1],
                store_id=r[2],
                file_id=r[3],
                content=r[4],
                page_no=r[5],
                score=float(r[6]),
                vector_rank=int(r[7]) if r[7] is not None else None,
                lexical_rank=int(r[8]) if r[8] is not None else None,
            )
            for r in rows
        ]

    def _bm25_ids(
        self,
        session: Session,
        *,
        project_id: UUID,
        store_ids: list[UUID],
        query_text: str,
        attr_clause: ColumnElement[bool] | None,
        file_ids: list[UUID] | None,
        limit: int,
    ) -> list[UUID]:
        """Passages containing any query word, best BM25 score first.

        Word rarity is based on the passages of all projects, because they share one
        index. The results come only from this project.
        """
        # The extension returns scores as negative numbers, and 0 when no word matches.
        score = Chunk.content.op("<@>", return_type=Double)(
            func.to_bm25query(query_text, _BM25_INDEX)
        )
        query = (
            select(Chunk.id, score.label("score"))
            .join(StoreFile, StoreFile.id == Chunk.store_file_id)
            .join(File, File.id == StoreFile.file_id)
            .where(
                Chunk.project_id == project_id,
                Chunk.store_id.in_(store_ids),
                StoreFile.status == "completed",
                File.archived_at.is_(None),
            )
            .order_by(score)
            .limit(limit)
        )
        if attr_clause is not None:
            query = query.where(attr_clause)
        if file_ids is not None:
            query = query.where(StoreFile.file_id.in_(file_ids))

        # Otherwise PostgreSQL may skip the index and split every passage of the project
        # into words again, which took 25 times longer with 3,320 passages. This is
        # a separate query so that the setting does not affect the vector search.
        session.execute(select(func.set_config("enable_sort", "off", True)))
        rows = session.execute(query, execution_options={JOINS_FILE: True}).all()
        session.execute(select(func.set_config("enable_sort", "on", True)))
        # The id breaks ties, so equal passages keep the same order between searches.
        return [r.id for r in sorted(rows, key=lambda r: (r.score, r.id)) if r.score < 0]
