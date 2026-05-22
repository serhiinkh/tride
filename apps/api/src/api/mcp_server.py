from __future__ import annotations

from typing import Any
from uuid import UUID

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import (
    AuthSettings,
    ClientRegistrationOptions,
    RevocationOptions,
)
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent
from starlette.applications import Starlette

from api.auth.oauth_provider import MCP_SCOPES, TrideOAuthProvider
from api.services import (
    ChunkNotFoundError,
    FileNotFoundError,
    FileService,
    ProjectSnapshotService,
    ProposedUpdateInvalidError,
    ProposedUpdateNotFoundError,
    ProposedUpdateService,
    SearchService,
)
from engine.config import get_settings
from engine.db import get_sessionmaker

JsonObject = dict[str, Any]


def create_mcp_app() -> Starlette:
    settings = get_settings()
    api_base = settings.api_base_url.rstrip("/")
    provider = TrideOAuthProvider()
    mcp = FastMCP(
        "Project Context",
        auth_server_provider=provider,
        stateless_http=True,
        auth=AuthSettings(
            issuer_url=api_base,
            resource_server_url=f"{api_base}/mcp",
            client_registration_options=ClientRegistrationOptions(
                enabled=True,
                valid_scopes=MCP_SCOPES,
                default_scopes=MCP_SCOPES,
            ),
            revocation_options=RevocationOptions(enabled=True),
            required_scopes=MCP_SCOPES,
        ),
    )

    @mcp.tool(name="search")
    async def search(query: str, top_k: int = 5) -> CallToolResult:
        """Search the authorized project and return ranked source chunks."""
        project_id = _current_project_id()
        with get_sessionmaker()() as session:
            hits = SearchService(session).search(
                project_id=project_id,
                query=query,
                top_k=top_k,
            )
        result = {
            "query": query,
            "top_k": top_k,
            "hits": [_normalise_hit(hit, rank=i + 1) for i, hit in enumerate(hits)],
        }
        result["summary"] = _format_search_summary(query, result["hits"])
        return _tool_result(result)

    @mcp.tool(name="query")
    async def query(question: str, top_k: int = 5) -> CallToolResult:
        """Answer a natural-language question using the authorized project's context."""
        project_id = _current_project_id()
        with get_sessionmaker()() as session:
            service = SearchService(session)
            hits = service.search(project_id=project_id, query=question, top_k=top_k)
            structured_hits = [
                _normalise_hit(hit, rank=i + 1) for i, hit in enumerate(hits)
            ]
            summary = service.summarize(
                query=question,
                contents=[hit["content"] for hit in structured_hits],
                include_prompt=False,
            )
        result = {
            "question": question,
            "answer": summary.answer,
            "hits": structured_hits,
            "summary": _format_query_summary(summary.answer, structured_hits),
        }
        return _tool_result(result)

    @mcp.tool(name="context")
    async def context(file_id: str, chunk_id: str, window: int = 2) -> CallToolResult:
        """Return neighboring chunks around a chunk from a prior search result."""
        project_id = _current_project_id()
        requested_file_id = UUID(file_id)
        try:
            with get_sessionmaker()() as session:
                chunks = FileService(session).get_chunk_context(
                    project_id=project_id,
                    chunk_id=UUID(chunk_id),
                    window=window,
                    active_only=True,
                )
        except (ValueError, ChunkNotFoundError, FileNotFoundError) as e:
            raise ValueError("chunk context not found for authorized project") from e
        if any(chunk.file_id != requested_file_id for chunk in chunks):
            raise ValueError("chunk_id does not belong to file_id")
        result = {
            "file_id": file_id,
            "chunk_id": chunk_id,
            "window": window,
            "chunks": [_normalise_chunk(chunk) for chunk in chunks],
        }
        result["summary"] = _format_context_summary(result["chunks"])
        return _tool_result(result)

    @mcp.tool(name="snapshot")
    async def snapshot() -> CallToolResult:
        """Return a compact manifest of active files in the authorized project."""
        project_id = _current_project_id()
        with get_sessionmaker()() as session:
            dto = ProjectSnapshotService(session).build(project_id)
        result = {
            "markdown": dto.markdown,
            "files": [
                {
                    "file_id": str(file.file_id),
                    "filename": file.filename,
                    "folder_path": file.folder_path,
                    "label": file.label,
                    "summary": file.summary,
                    "source_type": file.source_type,
                    "source_provider": file.source_provider,
                    "sha256": file.sha256,
                }
                for file in dto.files
            ],
            "warnings": [
                {
                    "kind": warning.kind,
                    "message": warning.message,
                    "target_file_id": (
                        str(warning.target_file_id)
                        if warning.target_file_id is not None
                        else None
                    ),
                    "proposal_id": (
                        str(warning.proposal_id)
                        if warning.proposal_id is not None
                        else None
                    ),
                }
                for warning in dto.warnings
            ],
            "generated_at": dto.generated_at.isoformat(),
            "summary": dto.markdown,
        }
        return _tool_result(result)

    @mcp.tool(name="propose_update")
    async def propose_update(
        file_id: str,
        title: str,
        problem: str,
        proposed_content: str | None = None,
        patch: str | None = None,
        rationale: str | None = None,
        citations: list[dict[str, Any]] | None = None,
    ) -> CallToolResult:
        """Record an agent-proposed resolution for a file in the authorized project."""
        token = _current_access_token()
        project_id = _current_project_id()
        try:
            target_file_id = UUID(file_id)
        except ValueError as e:
            raise ValueError("file_id must be a UUID") from e
        try:
            with get_sessionmaker()() as session:
                dto = ProposedUpdateService(session).create(
                    project_id=project_id,
                    target_file_id=target_file_id,
                    title=title,
                    problem=problem,
                    proposed_content=proposed_content,
                    patch=patch,
                    rationale=rationale,
                    citations=citations,
                    source_client_id=token.client_id,
                    source_user_id=getattr(token, "user_id", None),
                )
        except ProposedUpdateNotFoundError as e:
            raise ValueError("target file not found for authorized project") from e
        except ProposedUpdateInvalidError as e:
            raise ValueError(str(e)) from e
        result = _normalise_proposal(dto)
        result["summary"] = (
            f"Recorded proposed update {dto.id} for file {dto.target_file_id}. "
            "A user can resolve or dismiss it in the project API."
        )
        return _tool_result(result)

    return mcp.streamable_http_app()


def _current_project_id() -> UUID:
    token = _current_access_token()
    project_id = getattr(token, "project_id", None)
    if project_id is None:
        raise ValueError("OAuth token is missing project binding")
    return project_id


def _current_access_token() -> Any:
    token = get_access_token()
    if token is None:
        raise ValueError("OAuth token is missing")
    return token


def _tool_result(result: JsonObject) -> CallToolResult:
    summary = str(result.get("summary", ""))
    return CallToolResult(
        content=[TextContent(type="text", text=summary)],
        structuredContent={key: value for key, value in result.items() if key != "summary"},
    )


def _normalise_hit(hit: Any, *, rank: int) -> JsonObject:
    return {
        "rank": rank,
        "chunk_id": str(hit.chunk_id),
        "file_id": str(hit.file_id),
        "store_file_id": str(hit.store_file_id),
        "store_id": str(hit.store_id),
        "content": hit.content,
        "page_no": hit.page_no,
        "score": float(hit.score),
        "vector_rank": hit.vector_rank,
        "lexical_rank": hit.lexical_rank,
    }


def _normalise_chunk(chunk: Any) -> JsonObject:
    return {
        "chunk_id": str(chunk.id),
        "file_id": str(chunk.file_id),
        "store_file_id": str(chunk.store_file_id),
        "store_id": str(chunk.store_id),
        "ordinal": chunk.ordinal,
        "page_no": chunk.page_no,
        "content": chunk.content,
    }


def _normalise_proposal(proposal: Any) -> JsonObject:
    return {
        "proposal_id": str(proposal.id),
        "project_id": str(proposal.project_id),
        "target_file_id": str(proposal.target_file_id),
        "status": proposal.status,
        "title": proposal.title,
        "problem": proposal.problem,
        "proposed_content": proposal.proposed_content,
        "patch": proposal.patch,
        "rationale": proposal.rationale,
        "citations": proposal.citations,
        "source_client_id": proposal.source_client_id,
        "source_user_id": (
            str(proposal.source_user_id)
            if proposal.source_user_id is not None
            else None
        ),
        "created_at": proposal.created_at.isoformat(),
        "updated_at": proposal.updated_at.isoformat(),
        "status_changed_at": (
            proposal.status_changed_at.isoformat()
            if proposal.status_changed_at is not None
            else None
        ),
    }


def _format_search_summary(query: str, hits: list[JsonObject]) -> str:
    if not hits:
        return f'No hits found for "{query}".'
    lines = [f'Found {len(hits)} hits for "{query}".']
    lines.extend(_format_hit_line(hit) for hit in hits)
    return "\n".join(lines)


def _format_query_summary(answer: str, hits: list[JsonObject]) -> str:
    source_line = f"{len(hits)} source hits returned from search."
    return f"{answer}\n\n{source_line}" if answer else source_line


def _format_context_summary(chunks: list[JsonObject]) -> str:
    if not chunks:
        return "No neighboring chunks found."
    lines = [f"Loaded {len(chunks)} neighboring chunks in reading order."]
    for chunk in chunks:
        page = f" page={chunk['page_no']}" if chunk.get("page_no") is not None else ""
        lines.append(
            f"[ordinal {chunk.get('ordinal')}] chunk={chunk['chunk_id']}{page}\n"
            f"{_snippet(chunk['content'])}"
        )
    return "\n".join(lines)


def _format_hit_line(hit: JsonObject) -> str:
    page = f" page={hit['page_no']}" if hit.get("page_no") is not None else ""
    return (
        f"[{hit['rank']}] chunk={hit['chunk_id']} file={hit['file_id']}{page} "
        f"score={hit['score']:.4f}\n{_snippet(hit['content'])}"
    )


def _snippet(content: str, limit: int = 280) -> str:
    compact = " ".join(content.split())
    if len(compact) <= limit:
        return compact
    return f"{compact[: limit - 1]}..."
