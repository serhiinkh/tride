from __future__ import annotations

import sys
import types

from engine.config import Settings
from engine import db


def test_cloud_sql_iam_engine_uses_connector_creator(monkeypatch) -> None:
    created: dict[str, object] = {}
    connect_calls: list[dict[str, object]] = []

    class FakeConnector:
        def connect(self, *args, **kwargs):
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
    connector_module.Connector = lambda: FakeConnector()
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
