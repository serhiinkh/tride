"""Unit tests run isolated from the local application DB and the developer's
`.env` sign-in configuration."""

import pytest

from engine.config import get_settings
from engine.providers import decisions, usage

_OIDC_SETTINGS = (
    "OIDC_GOOGLE_CLIENT_ID",
    "OIDC_GOOGLE_CLIENT_SECRET",
    "OIDC_MICROSOFT_CLIENT_ID",
    "OIDC_MICROSOFT_CLIENT_SECRET",
    "OIDC_MICROSOFT_TENANT_ID",
)


@pytest.fixture(autouse=True)
def isolate_model_usage(monkeypatch):
    monkeypatch.setattr(usage, "persist_usage", lambda values: None)


@pytest.fixture(autouse=True)
def no_decision_model(monkeypatch):
    """Chat routing makes model requests, so it is off unless a test enables it."""
    monkeypatch.setenv("CHAT_DECISION_MODEL", "off")
    decisions.get_decision_provider.cache_clear()
    yield
    decisions.get_decision_provider.cache_clear()


@pytest.fixture(autouse=True)
def no_sign_in_providers(monkeypatch):
    """Start every test with provider sign-in off, as in CI. Tests that need a
    provider patch it in explicitly."""
    for name in _OIDC_SETTINGS:
        monkeypatch.setenv(name, "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
