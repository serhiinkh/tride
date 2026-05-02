from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from api.auth import auth_dependency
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
    EmptyVectorStoreIdsError,
    SearchService,
    VectorStoreNotFoundError,
)

router = APIRouter(prefix="/v1", tags=["search"])


@router.post("/search", response_model=SearchResponse)
def search(
    body: SearchRequest,
    workspace_id: UUID = Depends(auth_dependency),  # noqa: ARG001 -- auth required
    svc: SearchService = Depends(get_search_service),
) -> SearchResponse:
    try:
        hits = svc.search(
            workspace_id=workspace_id,
            vector_store_ids=body.vector_store_ids,
            query=body.query,
            top_k=body.top_k,
            score_threshold=body.score_threshold,
            filter=body.filter,
        )
    except EmptyVectorStoreIdsError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    except VectorStoreNotFoundError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    return SearchResponse(hits=[HitOut(**h.__dict__) for h in hits])


@router.post("/query", response_model=QueryResponse)
def query(
    body: QueryRequest,
    workspace_id: UUID = Depends(auth_dependency),  # noqa: ARG001 -- auth required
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
