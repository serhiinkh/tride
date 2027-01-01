"""Unit tests run isolated from the local application DB and the developer's
`.env` sign-in configuration."""

from types import SimpleNamespace

import pytest

from engine.config import get_settings
from engine.providers import decisions, usage
from engine.services import AppSettingsService, embedding_state_service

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
def no_embedding_check_at_startup(monkeypatch):
    """Starting the API compares its settings with the database, which is not there
    in CI. The check has its own tests."""
    monkeypatch.setattr(
        embedding_state_service,
        "EmbeddingStateService",
        lambda session: SimpleNamespace(check=lambda: None),
    )
    # Most tests have no key for a model.
    monkeypatch.setattr(embedding_state_service, "check_model_settings", lambda settings: None)


@pytest.fixture(autouse=True)
def no_decision_model(monkeypatch):
    """Chat routing makes model requests, so it is off unless a test enables it."""
    monkeypatch.setenv("DECISION_MODEL", "off")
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


@pytest.fixture(autouse=True)
def fixed_document_block_id(monkeypatch):
    """Prompts mark document text with a random id. Tests need a known one."""
    monkeypatch.setattr(
        "engine.document_text.secrets", SimpleNamespace(token_hex=lambda _size: "test")
    )


@pytest.fixture
def google_drive_on(monkeypatch):
    """For tests whose database has no app settings."""
    monkeypatch.setattr(AppSettingsService, "google_drive_is_on", lambda self: True)
