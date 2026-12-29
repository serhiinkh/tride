"""Deleting a project also removes its files, saved versions and logo from storage."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from api.services.avatar_service import AvatarService
from api.services.project_service import ProjectService
from engine.ingestion import handlers
from engine.storage import local
from engine.storage.gcs import GCSFileStorage
from engine.storage.local import LocalDiskStorage


class FakeSession:
    def __init__(self, steps: list[str]) -> None:
        self.flush = lambda: steps.append("flush")
        self.commit = lambda: steps.append("commit")

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        pass


def project_service(steps: list[str], enqueue) -> ProjectService:
    service = ProjectService.__new__(ProjectService)
    service._session = FakeSession(steps)
    service._projects = SimpleNamespace(
        get=lambda _: SimpleNamespace(), delete=lambda _: steps.append("delete")
    )
    service._sources = SimpleNamespace(list_with_access=lambda _: [])
    service._connector_access = SimpleNamespace(
        stored_access=lambda _: [], release=lambda _: steps.append("release")
    )
    service._queue = SimpleNamespace(enqueue=enqueue)
    return service


def test_the_job_is_queued_before_the_commit() -> None:
    steps: list[str] = []
    project_id = uuid4()

    def enqueue(name: str, payload: dict) -> None:
        assert payload == {"project_id": str(project_id)}
        steps.append(name)

    project_service(steps, enqueue).delete(project_id)
    assert steps == ["delete", "flush", "delete_project_files_job", "commit", "release"]


def test_a_queue_that_is_down_stops_the_deletion() -> None:
    steps: list[str] = []

    def enqueue(name: str, payload: dict) -> None:
        raise ConnectionError("queue down")

    with pytest.raises(ConnectionError):
        project_service(steps, enqueue).delete(uuid4())
    assert "commit" not in steps


@pytest.fixture
def storage(tmp_path) -> LocalDiskStorage:
    return LocalDiskStorage(str(tmp_path / "files"))


def run_job(monkeypatch, storage: LocalDiskStorage, project_id: UUID, *, exists: bool) -> None:
    monkeypatch.setattr(handlers, "get_sessionmaker", lambda: lambda: FakeSession([]))
    monkeypatch.setattr(
        handlers,
        "ProjectRepository",
        lambda _: SimpleNamespace(lock=lambda _: SimpleNamespace() if exists else None),
    )
    monkeypatch.setattr(handlers, "get_file_storage", lambda: storage)
    handlers.delete_project_files_job({"project_id": str(project_id)})


def test_the_job_removes_everything_of_this_project_only(monkeypatch, storage) -> None:
    deleted, other = uuid4(), uuid4()
    keys = {
        project: [
            f"{project}/{uuid4()}",
            f"{project}/versions/{uuid4()}/1",
            AvatarService.key("projects", project, "a"),
        ]
        for project in (deleted, other)
    }
    person = AvatarService.key("users", deleted, "a")
    for key in (*keys[deleted], *keys[other], person):
        storage.put(key, b"text", "text/plain")

    run_job(monkeypatch, storage, deleted, exists=False)
    run_job(monkeypatch, storage, deleted, exists=False)  # delivered twice

    for key in keys[deleted]:
        with pytest.raises(FileNotFoundError):
            storage.get(key)
    for key in (*keys[other], person):
        assert storage.get(key) == b"text"


def test_the_job_keeps_the_files_of_a_project_that_still_exists(monkeypatch, storage) -> None:
    project_id = uuid4()
    storage.put(f"{project_id}/a", b"text", "text/plain")
    run_job(monkeypatch, storage, project_id, exists=True)
    assert storage.get(f"{project_id}/a") == b"text"


@pytest.mark.parametrize("folder", ["", ".", "a/.."])
def test_local_storage_refuses_to_delete_itself(monkeypatch, storage, folder: str) -> None:
    # Nothing is ever deleted here, also when the check is broken.
    removed: list = []
    monkeypatch.setattr(local, "shutil", SimpleNamespace(rmtree=removed.append))
    with pytest.raises(ValueError):
        storage.delete_folder(folder)
    assert removed == []


def test_cloud_storage_deletes_only_below_the_folder() -> None:
    names = {"abc/1", "abc/versions/2", "abcd/3"}

    class Bucket:
        def list_blobs(self, prefix: str):
            return [SimpleNamespace(name=name) for name in sorted(names) if name.startswith(prefix)]

        def blob(self, key: str):
            return SimpleNamespace(exists=lambda: key in names, delete=lambda: names.remove(key))

    storage = GCSFileStorage("bucket")
    storage.__dict__["_bucket"] = Bucket()
    storage.delete_folder("abc")
    assert names == {"abcd/3"}
    with pytest.raises(ValueError):
        storage.delete_folder("")
