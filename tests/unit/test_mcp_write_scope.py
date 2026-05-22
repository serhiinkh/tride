from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.mcp_server import _require_scope


def test_require_scope_accepts_write_scope() -> None:
    _require_scope(SimpleNamespace(scopes=["search:read", "files:write"]), "files:write")


def test_require_scope_rejects_token_without_write_scope() -> None:
    with pytest.raises(PermissionError, match="files:write"):
        _require_scope(SimpleNamespace(scopes=["search:read", "files:read"]), "files:write")
