"""A deployment outside us-central1 must build and store everything in its own region."""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _setup_script():
    spec = importlib.util.spec_from_file_location("setup_gcp", ROOT / "scripts/setup_gcp.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_setup_builds_every_image_in_the_chosen_region(monkeypatch: pytest.MonkeyPatch) -> None:
    script = _setup_script()
    commands: list[list[str]] = []
    monkeypatch.setattr(script.Step, "run", lambda self: commands.append(self.command) or True)
    monkeypatch.setattr(script, "yes_no", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        script.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args, 1, "", ""),
    )

    assert script.run_deploy("my-project", "europe-west1") is True

    builds = [command for command in commands if "builds" in command]
    assert [re.search(r"apps/(\w+)/", " ".join(command))[1] for command in builds] == [
        "api",
        "web",
        "parse",
    ]
    for command in builds:
        assert "--region=europe-west1" in command
        assert "--substitutions=_REGION=europe-west1" in command
    first_full_apply = next(i for i, c in enumerate(commands) if "-var=image_tag=latest" in c)
    assert all(commands.index(build) < first_full_apply for build in builds)


@pytest.mark.skipif(shutil.which("make") is None, reason="needs make")
def test_make_deploy_uses_the_terraform_project_and_region(tmp_path: Path) -> None:
    (tmp_path / "terraform.tfvars").write_text(
        'project_id     = "eu-project"\nregion = "europe-west1" # comment\n'
    )
    (tmp_path / "Makefile").write_text((ROOT / "Makefile").read_text())

    result = subprocess.run(
        ["make", "-n", "deploy", f"TF_ENV_DIR={tmp_path}", "DEPLOY_TAG=test"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"},
    )

    assert "us-central1" not in result.stdout
    assert result.stdout.count("--substitutions=_REGION=europe-west1,") == 3
    assert "--project=eu-project" in result.stdout
    assert "europe-west1-docker.pkg.dev/eu-project/tride/api:test" in result.stdout
