"""Client IDs that agents can use without registering first.

They are public names, not secrets. A person still approves every connection.
"""

from __future__ import annotations

from ipaddress import ip_address

from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull
from pydantic import AnyUrl

AGENT_CLIENT_NAMES = {
    "tride-codex": "Codex",
    "tride-claude-code": "Claude Code",
    "tride-agent": "AI agent",
}


class BuiltInAgentClient(OAuthClientInformationFull):
    """Gets the approval on the person's own computer, on any port (RFC 8252, 7.3)."""

    def validate_redirect_uri(self, redirect_uri: AnyUrl | None) -> AnyUrl:
        if redirect_uri is None or not _is_this_computer(redirect_uri):
            raise InvalidRedirectUriError(
                "redirect_uri must be an http address on this computer, such as http://127.0.0.1:PORT"
            )
        return redirect_uri


def built_in_agent_client(client_id: str, scopes: list[str]) -> BuiltInAgentClient | None:
    name = AGENT_CLIENT_NAMES.get(client_id)
    if name is None:
        return None
    return BuiltInAgentClient(
        client_id=client_id,
        client_name=name,
        scope=" ".join(scopes),
        token_endpoint_auth_method="none",
    )


def _is_this_computer(uri: AnyUrl) -> bool:
    if uri.scheme != "http" or uri.username or uri.password or uri.fragment:
        return False
    host = (uri.host or "").strip("[]")
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False
