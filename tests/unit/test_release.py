from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def release(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location("release", ROOT / "scripts/release.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop("setup_gcp", None)


@pytest.mark.parametrize(
    ("wanted", "tags", "tested", "last"),
    [
        ("0.1.0-rc.1", [], None, None),
        ("0.1.0-rc.10", ["v0.1.0-rc.9"], None, None),
        ("0.1.0", ["v0.1.0-rc.2", "v0.1.0-rc.10"], "0.1.0-rc.10", None),
        ("0.2.0-rc.1", ["v0.1.0", "v0.1.0-rc.1", "vote"], None, "0.1.0"),
        ("0.10.0-rc.1", ["v0.9.0", "v0.2.0"], None, "0.9.0"),
        # Without its own candidate, a release is built from the newest main.
        ("0.1.0", [], None, None),
        ("0.1.1", ["v0.1.0", "v0.1.0-rc.1", "v0.2.0-rc.1"], None, "0.1.0"),
        # A fix can go out while a larger version is still tested.
        ("0.1.1-rc.1", ["v0.1.0", "v0.2.0-rc.1"], None, "0.1.0"),
    ],
)
def test_allowed_versions(release, wanted, tags, tested, last) -> None:
    version, source, previous = release.check(wanted, tags)
    assert str(version) == wanted
    assert (source and str(source), previous and str(previous)) == (tested, last)


@pytest.mark.parametrize(
    ("wanted", "tags", "reason"),
    [
        ("v0.1.0", [], "not a version"),
        ("0.1", [], "not a version"),
        ("0.01.0", [], "not a version"),
        ("0.1.0-beta.1", [], "not a version"),
        ("0.1.0-rc.0", [], "not a version"),
        ("0.1.0\nx=1", [], "not a version"),
        ("0.1.0", ["v0.1.0"], "already published"),
        ("0.1.0-rc.1", ["v0.1.0-rc.1"], "already published"),
        ("0.1.0-rc.2", ["v0.1.0-rc.3"], "not newer"),
        ("0.1.0-rc.2", ["v0.1.0", "v0.1.0-rc.1"], "not newer"),
        ("0.1.5-rc.1", ["v0.2.0"], "not newer"),
    ],
)
def test_refused_versions(release, wanted, tags, reason) -> None:
    with pytest.raises(SystemExit, match=reason):
        release.check(wanted, tags)


def outputs(release, monkeypatch, tmp_path, version: str, answers: dict[str, str]) -> dict:
    file = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(file))
    monkeypatch.setenv("VERSION", version)
    monkeypatch.setattr(release, "run", lambda *command: answers[" ".join(command[:2])])
    release.main()
    return dict(line.split("=", 1) for line in file.read_text().splitlines())


@pytest.mark.parametrize("version", ["0.1.0-rc.1", "0.1.0"])
def test_the_newest_main_gets_the_images_that_the_setup_looks_for(
    release, monkeypatch, tmp_path, version: str
) -> None:
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    answers = {"git tag": "", "git rev-parse": "abc", "gh run": '[{"conclusion": "success"}]'}
    found = outputs(release, monkeypatch, tmp_path, version, answers)
    images = {image["app"]: image["tag"] for image in json.loads(found["images"])}
    postgres = images.pop("postgres")
    assert images == {app: release.source_tag(app) for app in ("api", "web", "parse")}
    assert postgres == release.source_tag("postgres", ("infra/postgres",))
    assert all((ROOT / image["file"]).is_file() for image in json.loads(found["images"]))
    assert (found["commit"], found["tested"]) == ("abc", "")


@pytest.mark.parametrize("newer", ["0", "3"])
def test_a_release_takes_the_commit_and_images_of_its_candidate(
    release, monkeypatch, tmp_path, capsys, newer: str
) -> None:
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    answers = {"git tag": "v0.1.0-rc.1", "git rev-parse": "tested-commit"}
    answers["git rev-list"] = newer
    found = outputs(release, monkeypatch, tmp_path, "0.1.0", answers)
    assert (found["commit"], found["tested"]) == ("tested-commit", "0.1.0-rc.1")
    assert ("Changes on main since then: 3." in capsys.readouterr().out) is (newer == "3")
    assert found["images"] == "[]"


@pytest.mark.parametrize("runs", ["[]", '[{"conclusion": "failure"}]', '[{"conclusion": ""}]'])
def test_nothing_is_published_without_passed_checks(release, monkeypatch, tmp_path, runs) -> None:
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    answers = {"git tag": "", "git rev-parse": "abc", "gh run": runs}
    with pytest.raises(SystemExit, match="have not passed"):
        outputs(release, monkeypatch, tmp_path, "0.1.0-rc.1", answers)


def test_only_main_is_published(release, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("GITHUB_REF", "refs/heads/feature")
    with pytest.raises(SystemExit, match="main branch"):
        outputs(release, monkeypatch, tmp_path, "0.1.0-rc.1", {})


def test_the_trial_uses_the_images_that_are_published(release) -> None:
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    trial = (ROOT / "apps/site/public/try.sh").read_text()
    assert set(release.IMAGE_SOURCES) == {"api", "web", "parse"}
    assert workflow.count("for app in api web parse postgres; do") == 2
    assert "for image in api web parse postgres; do" in trial
