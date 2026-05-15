"""Search + LLM query, scoped to a project's default store."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.auth.project_token import ProjectAccessContext, require_project_read_access
from api.dependencies import get_search_service
from api.schemas import (
    HitOut,
    PromptDebug,
    QueryRequest,
    QueryResponse,
    SearchRequest,
    SearchResponse,
)
from api.services import (
    DefaultStoreMissingError,
    SearchService,
    StoreNotFoundError,
)

router = APIRouter(
    prefix="/v1/projects/{project_id}",
    tags=["search"],
)


@router.post("/search", response_model=SearchResponse)
def search(
    project_id: UUID,
    body: SearchRequest,
    store_id: UUID | None = Query(default=None),
    _: ProjectAccessContext = Depends(require_project_read_access("search:read")),
    svc: SearchService = Depends(get_search_service),
) -> SearchResponse:
    try:
        hits = svc.search(
            project_id=project_id,
            query=body.query,
            top_k=body.top_k,
            score_threshold=body.score_threshold,
            filter=body.filter,
            store_id=store_id,
        )
    except StoreNotFoundError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    except DefaultStoreMissingError:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "project default store missing")
    return SearchResponse(hits=[HitOut(**h.__dict__) for h in hits])


@router.post("/query", response_model=QueryResponse)
def query(
    project_id: UUID,  # noqa: ARG001 -- path param needed for auth dep
    body: QueryRequest,
    _: ProjectAccessContext = Depends(require_project_read_access("search:read")),
    svc: SearchService = Depends(get_search_service),
) -> QueryResponse:
    result = svc.summarize(
        query=body.query,
        contents=[h.content for h in body.hits],
        include_prompt=body.include_prompt,
    )
    return QueryResponse(
        answer=result.answer,
        prompt=PromptDebug(system=result.prompt.system, user=result.prompt.user)
        if result.prompt
        else None,
    )
