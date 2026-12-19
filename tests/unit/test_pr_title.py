import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.check_pr_title import is_valid_title


@pytest.mark.parametrize(
    "title",
    [
        "feat: add document discovery",
        "fix(web): hide duplicate project action",
        "docs(api): clarify pagination",
        "refactor(engine)!: change the retrieval contract",
        "feat!: change the response format",
        "ci: validate pull requests",
        "revert: restore the previous parser",
        "test(api/auth): cover project isolation",
    ],
)
def test_accepts_conventional_titles(title: str) -> None:
    assert is_valid_title(title)


@pytest.mark.parametrize(
    "title",
    [
        "",
        "Update project actions",
        "Fix(web): hide duplicate action",
        "feature: add discovery",
        "fix(): hide duplicate action",
        "fix(Web): hide duplicate action",
        "fix: ",
        "fix:  ",
        "fix: missing newline\nsecond line",
        "fix: carriage\rreturn",
        "fix(web):missing space",
        " fix: leading whitespace",
        "fix: trailing whitespace ",
    ],
)
def test_rejects_nonconventional_titles(title: str) -> None:
    assert not is_valid_title(title)


@pytest.mark.parametrize("title, expected_code", [("ci: validate changes", 0), ("Update CI", 1)])
def test_cli_accepts_title_from_environment(title: str, expected_code: int) -> None:
    script = Path(__file__).resolve().parents[2] / "scripts/check_pr_title.py"
    result = subprocess.run(
        [sys.executable, str(script)],
        env={**os.environ, "PR_TITLE": title},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == expected_code
