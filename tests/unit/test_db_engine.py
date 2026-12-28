from __future__ import annotations

import sys
import threading
import time
import types

import pytest
from sqlalchemy.exc import OperationalError

from engine.config import Settings
from engine import db


def test_cloud_sql_iam_engine_uses_connector_creator(monkeypatch) -> None:
    created: dict[str, object] = {}
    connect_calls: list[dict[str, object]] = []

    class FakeConnector:
        async def connect_async(self, *args, **kwargs):
            connect_calls.append({"args": args, "kwargs": kwargs})
            return object()

    class FakeIPTypes:
        PRIVATE = object()
        PUBLIC = object()
        PSC = object()

        @classmethod
        def __class_getitem__(cls, item: str):
            return getattr(cls, item)

    connector_module = types.ModuleType("google.cloud.sql.connector")
    connector_module.Connector = lambda loop: FakeConnector()
    connector_module.IPTypes = FakeIPTypes
    monkeypatch.setitem(sys.modules, "google.cloud.sql.connector", connector_module)

    def fake_create_engine(url: str, **kwargs):
        created["url"] = url
        created.update(kwargs)
        return object()

    monkeypatch.setattr(db, "create_engine", fake_create_engine)

    settings = Settings(
        cloud_sql_connection_name="project:region:instance",
        database_name="tride",
        database_user="api@project.iam",
        database_pool_size=3,
        database_max_overflow=2,
    )

    db._cloud_sql_iam_engine(settings)
    created["creator"]()

    assert created["url"] == "postgresql+pg8000://"
    assert created["pool_size"] == 3
    assert created["max_overflow"] == 2
    assert connect_calls == [
        {
            "args": ("project:region:instance", "pg8000"),
            "kwargs": {
                "user": "api@project.iam",
                "db": "tride",
                "enable_iam_auth": True,
                "ip_type": FakeIPTypes.PRIVATE,
            },
        }
    ]


def test_a_database_that_does_not_answer_is_given_up(monkeypatch) -> None:
    attempts: list[int] = []
    release = threading.Event()

    class HangingConnector:
        async def connect_async(self, *args, **kwargs):
            attempts.append(1)
            # The real one also blocks its loop here.
            release.wait(5)

    module = types.ModuleType("google.cloud.sql.connector")
    module.Connector = lambda loop: HangingConnector()
    module.IPTypes = types.SimpleNamespace(PRIVATE=object())
    monkeypatch.setitem(sys.modules, "google.cloud.sql.connector", module)
    monkeypatch.setattr(db, "CONNECT_SECONDS", 0.1)
    engine = db._cloud_sql_iam_engine(
        Settings(cloud_sql_connection_name="project:region:instance", database_user="api")
    )

    started = time.monotonic()
    for _ in range(3):
        with pytest.raises(db.DatabaseUnavailableError):
            engine.connect()
    assert time.monotonic() - started < 2
    release.set()
    time.sleep(0.1)
    # The attempts that waited behind the first one never start.
    assert attempts == [1]


def test_only_a_missing_connection_counts_as_unavailable() -> None:
    deadlock = OperationalError("SELECT 1", {}, Exception("deadlock detected"))
    lost = OperationalError("SELECT 1", {}, Exception("closed"), connection_invalidated=True)
    never = OperationalError(None, None, Exception("connection refused"))
    assert not db.is_database_unavailable(deadlock)
    assert not db.is_database_unavailable(ValueError())
    assert db.is_database_unavailable(lost)
    assert db.is_database_unavailable(never)
