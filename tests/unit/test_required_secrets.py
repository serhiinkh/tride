"""Tride runs without secrets only while nobody else can reach it (D-064)."""

from __future__ import annotations

import pytest

from engine.config import MissingSecretsError, Settings

PUBLIC = "https://tride.example.com"
LOCAL = "http://localhost:18000"


def _settings(web: str = LOCAL, api: str = LOCAL, jwt: str = "", connector: str = "") -> Settings:
    return Settings(
        _env_file=None,
        WEB_BASE_URL=web,
        API_BASE_URL=api,
        jwt_secret=jwt,
        connector_token_secret=connector,
    )


@pytest.mark.parametrize("url", [LOCAL, "http://127.0.0.1:15173", "http://[::1]:15173"])
def test_local_use_needs_no_secrets(url: str) -> None:
    _settings(web=url, api=url).require_secrets(sessions=True)


@pytest.mark.parametrize(
    "urls",
    [
        {"web": PUBLIC},
        {"api": PUBLIC},
        {"web": "http://192.168.1.20:15173"},
        {"web": "http://localhost.example.com"},
        {"web": "tride.example.com"},
    ],
)
def test_reachable_installs_refuse_to_start_without_secrets(urls: dict[str, str]) -> None:
    with pytest.raises(MissingSecretsError, match="JWT_SECRET and CONNECTOR_TOKEN_SECRET"):
        _settings(**urls).require_secrets(sessions=True)
    with pytest.raises(MissingSecretsError, match="Set CONNECTOR_TOKEN_SECRET before"):
        _settings(**urls, jwt=" ").require_secrets(sessions=False)


def test_which_secrets_are_enough() -> None:
    # The JWT secret also protects stored Drive access when it is the only one.
    _settings(web=PUBLIC, jwt="a").require_secrets(sessions=True)
    # The cloud job receiver has no session secret.
    _settings(web=PUBLIC, connector="a").require_secrets(sessions=False)
    with pytest.raises(MissingSecretsError, match="Set JWT_SECRET before"):
        _settings(web=PUBLIC, connector="a").require_secrets(sessions=True)
