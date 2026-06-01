"""Docling parse service.

Single responsibility: receive a GCS storage key, fetch the file, run the
Docling pipeline, and return the resulting chunks as JSON.  All parsing
compute stays in this container — api and worker images need no Docling deps.

Auth: Cloud Run IAM (roles/run.invoker on the parse SA). Cloud Run validates
the OIDC token before the request reaches this handler; no app-level auth
needed.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

from engine.logging import (
    bind_trace_context,
    clear_trace_context,
    configure_logging,
    parse_cloud_trace_context,
)
from engine.ingestion.docling_pipeline import DocumentTooLargeError, parse_and_chunk
from engine.storage import get_file_storage

configure_logging()
log = logging.getLogger(__name__)

app = FastAPI(title="parse")


@app.middleware("http")
async def trace_context_middleware(request: Request, call_next):
    bind_trace_context(parse_cloud_trace_context(request.headers.get("x-cloud-trace-context")))
    try:
        return await call_next(request)
    finally:
        clear_trace_context()


class ParseRequest(BaseModel):
    storage_key: str
    filename: str
    chunking_strategy: dict | None = None


class ChunkOut(BaseModel):
    ordinal: int
    content: str
    page_no: int | None
    token_count: int | None


class ParseResponse(BaseModel):
    chunks: list[ChunkOut]


class ParseErrorDetail(BaseModel):
    message: str
    word_count: int
    limit: int


@app.get("/healthz")
def health() -> dict:
    return {"status": "ok"}


@app.post("/parse", response_model=ParseResponse)
def parse(req: ParseRequest) -> ParseResponse:
    try:
        data = get_file_storage().get(req.storage_key)
    except Exception as exc:
        log.exception("parse: failed to fetch storage_key=%s", req.storage_key)
        raise HTTPException(status_code=500, detail=f"storage fetch failed: {exc}") from exc

    try:
        chunks = parse_and_chunk(
            filename=req.filename,
            data=data,
            chunking_strategy=req.chunking_strategy,
        )
    except DocumentTooLargeError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "word_count": exc.word_count, "limit": exc.limit},
        ) from exc
    except Exception as exc:
        log.exception("parse: docling failed for filename=%s", req.filename)
        raise HTTPException(status_code=500, detail=f"parse failed: {exc}") from exc

    return ParseResponse(
        chunks=[
            ChunkOut(
                ordinal=c.ordinal,
                content=c.content,
                page_no=c.page_no,
                token_count=c.token_count,
            )
            for c in chunks
        ]
    )
