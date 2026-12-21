"""Unit provider calls must never write telemetry to the local application DB."""

import pytest

from engine.providers import usage


@pytest.fixture(autouse=True)
def isolate_model_usage(monkeypatch):
    monkeypatch.setattr(usage, "persist_usage", lambda values: None)
