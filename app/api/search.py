from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import auth_dependency
from app.db import get_session
from app.models import VectorStore
from app.rag.query import search as rag_search, summarize
from app.schemas import (
    HitOut,
    PromptDebug,
    QueryRequest,
    QueryResponse,
    SearchRequest,
    SearchResponse,
)

router = APIRouter(prefix="/v1", tags=["search"])


@router.post("/search", response_model=SearchResponse)
def search(
    body: SearchRequest,
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> SearchResponse:
    _require_stores(session, workspace_id, body.vector_store_ids)
    hits = rag_search(
        session,
        workspace_id=workspace_id,
        vector_store_ids=body.vector_store_ids,
        query=body.query,
        top_k=body.top_k,
        score_threshold=body.score_threshold,
        filter=body.filter,
    )
    return SearchResponse(hits=[HitOut(**h.__dict__) for h in hits])


@router.post("/query", response_model=QueryResponse)
def query(
    body: QueryRequest,
    workspace_id: UUID = Depends(auth_dependency),  # noqa: ARG001 -- auth required
) -> QueryResponse:
    result = summarize(
        query=body.query,
        contents=[h.content for h in body.hits],
        include_prompt=body.include_prompt,
    )
    return QueryResponse(
        answer=result.answer,
        prompt=PromptDebug(**result.prompt.__dict__) if result.prompt else None,
    )


def _require_stores(session: Session, workspace_id: UUID, ids: list[UUID]) -> None:
    if not ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "vector_store_ids must not be empty")
    found = session.execute(
        select(VectorStore.id).where(
            VectorStore.workspace_id == workspace_id, VectorStore.id.in_(ids)
        )
    ).scalars().all()
    missing = set(ids) - set(found)
    if missing:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"vector stores not found: {sorted(str(m) for m in missing)}",
        )
