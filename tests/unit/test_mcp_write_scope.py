from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from api import mcp_server
from api.mcp_server import (
    _changed_file_result,
    _INSTRUCTIONS,
    _format_suggested_updates_summary,
    _require_scope,
    _suggested_update_status_filter,
)


def test_require_scope_accepts_write_scope() -> None:
    _require_scope(SimpleNamespace(scopes=["search:read", "files:write"]), "files:write")


def test_require_scope_rejects_token_without_write_scope() -> None:
    with pytest.raises(ToolError, match="files:write"):
        _require_scope(SimpleNamespace(scopes=["search:read", "files:read"]), "files:write")


def test_suggested_update_status_filter_supports_all() -> None:
    assert _suggested_update_status_filter("open") == "open"
    assert _suggested_update_status_filter("applied") == "resolved"
    assert _suggested_update_status_filter("all") is None
    assert _suggested_update_status_filter("") is None
    assert _suggested_update_status_filter(None) is None


def test_format_suggested_updates_summary_includes_ids_and_targets() -> None:
    summary = _format_suggested_updates_summary(
        [
            {
                "suggested_update_id": "suggestion-1",
                "status": "open",
                "target_file_id": "file-1",
                "title": "Update test file",
            }
        ],
        status="open",
    )

    assert "Found 1 suggested updates with status open." in summary
    assert "suggestion-1 status=open file=file-1: Update test file" in summary


def test_a_changed_file_reminds_the_agent_of_other_files_in_both_parts_of_the_reply() -> None:
    result = _changed_file_result({"id": "file-1", "summary": "Applied patch."})

    assert result.structured_content["id"] == "file-1"
    assert "ask if you should update it" in result.structured_content["next_step"]
    assert result.content[0].text == f"Applied patch. {result.structured_content['next_step']}"


def test_agents_are_told_to_make_an_agreed_change_with_tools_that_exist(monkeypatch) -> None:
    servers = []

    class Server(mcp_server.MCPServer):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            servers.append(self)

    monkeypatch.setattr(mcp_server, "MCPServer", Server)
    mcp_server.create_mcp_app()
    names = {tool.name for tool in asyncio.run(servers[0].list_tools())}
    named = set(re.findall(r"`([a-z_]+)`", _INSTRUCTIONS))

    assert {"apply_text_patch", "apply_suggested_update", "suggest_update"} <= named
    assert named - {"reason"} <= names
    assert "Never change a file without the user's yes" in _INSTRUCTIONS
