"""A deployment outside us-central1 must build and store everything in its own region."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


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
