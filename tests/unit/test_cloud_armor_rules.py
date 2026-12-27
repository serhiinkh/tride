"""Terraform cannot check these patterns. Google refuses them only while it creates the rules."""

import re
from pathlib import Path

MAIN = Path(__file__).resolve().parents[2] / "infra/terraform/environments/dev/main.tf"
PATTERNS = re.findall(r"\.matches\('([^']+)'\)", MAIN.read_text())


def test_patterns_have_no_capture_groups() -> None:
    assert len(PATTERNS) == 3
    for pattern in PATTERNS:
        assert re.compile(pattern).groups == 0, pattern


def test_patterns_match_the_limited_paths() -> None:
    def limited(path: str) -> bool:
        return any(re.search(pattern, path) for pattern in PATTERNS)

    for path in (
        "/v1/auth/login",
        "/v1/auth/activate/",
        "/token",
        "/revoke",
        "/mcp",
        "/mcp/",
        "/mcp/anything",
        "/.well-known/oauth-protected-resource/mcp",
    ):
        assert limited(path), path
    for path in ("/", "/v1/auth/me", "/tokens", "/mcpx", "/well-known"):
        assert not limited(path), path
