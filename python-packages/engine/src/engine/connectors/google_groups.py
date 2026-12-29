"""Reads who is in a Google group, with the access of a Google Workspace administrator."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import jwt

from engine.connectors.google_drive import GoogleAccess, GoogleDriveAPIError

GOOGLE_GROUPS_SCOPE = "https://www.googleapis.com/auth/admin.directory.group.readonly"

_DIRECTORY_URL = "https://admin.googleapis.com/admin/directory/v1"


class GoogleGroupsAPIOffError(GoogleDriveAPIError):
    def __init__(self) -> None:
        super().__init__("The Admin SDK API is not enabled in your Google Cloud project.")


class GoogleGroupsForbiddenError(GoogleDriveAPIError):
    def __init__(self) -> None:
        super().__init__(
            "This Google account may not read groups. Connect with a Google Workspace administrator."
        )


class GoogleGroupsProvider(GoogleAccess):
    # The email only tells administrators which account is connected.
    scopes = ("openid", "email", GOOGLE_GROUPS_SCOPE)

    @staticmethod
    def email_of(credentials: dict[str, Any]) -> str:
        """From the ID token that Google just sent directly to Tride, so its signature does not
        need a check."""
        claims = jwt.decode(credentials["id_token"], options={"verify_signature": False})
        return str(claims["email"]).lower()

    def check(self, credentials: dict[str, Any]) -> dict[str, Any]:
        """Raise unless this account may read the groups of its Google Workspace. Returns the
        credentials, which can be new."""
        credentials = self._fresh_credentials(credentials)
        response = self._client.get(
            f"{_DIRECTORY_URL}/groups",
            headers=self._headers(credentials),
            params={"customer": "my_customer", "maxResults": 1},
        )
        if _is_api_off(response.text):
            raise GoogleGroupsAPIOffError()
        # An account without Google Workspace gets 400 or 404.
        if response.status_code in (400, 401, 403, 404) and not _is_limit(response.text):
            raise GoogleGroupsForbiddenError()
        self._json_or_error(response, "read Google Groups")
        return credentials

    def members(self, credentials: dict[str, Any], group: str) -> set[tuple[str, str]] | None:
        """People in the group, also through groups inside it. None for a group that this
        account may not read, such as one of another company."""
        found: set[tuple[str, str]] = set()
        page_token: str | None = None
        while True:
            params: dict[str, Any] = {"includeDerivedMembership": "true", "maxResults": 200}
            if page_token:
                params["pageToken"] = page_token
            response = self._client.get(
                f"{_DIRECTORY_URL}/groups/{quote(group, safe='')}/members",
                headers=self._headers(credentials),
                params=params,
            )
            if response.status_code in (403, 404) and not _is_limit(response.text):
                return None
            data = self._json_or_error(response, "read the members of a Google group")
            for member in data.get("members") or []:
                if member.get("type") == "CUSTOMER":
                    # Everyone in the company. The group has one of its domains.
                    found.add(("domain", group.rpartition("@")[2]))
                elif member.get("type") == "USER" and member.get("email"):
                    found.add(("user", str(member["email"]).strip().lower()))
            page_token = data.get("nextPageToken")
            if not page_token:
                return found


def _is_api_off(text: str) -> bool:
    return "accessNotConfigured" in text or "SERVICE_DISABLED" in text


def _is_limit(text: str) -> bool:
    """Google also answers 403 when Tride asks too often. That says nothing about access."""
    return "LimitExceeded" in text or "quotaExceeded" in text
