"""The guided cloud setup, run in a copy with fake `gcloud` and `terraform` commands."""

from __future__ import annotations

import importlib.util
import json
import shutil
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CLIENT_ID = "123-abc.apps.googleusercontent.com"
CREATE_DATABASE = {
    "mode": "managed",
    "type": "google_sql_database_instance",
    "address": "module.cloud_sql.google_sql_database_instance.this",
    "change": {"actions": ["create"]},
}
FIRST_RUN = [
    "1",  # the only project
    "",  # Belgium
    "",  # Team
    "",  # protect the data
    "",  # free address
    CLIENT_ID,
    "",  # me
    "",  # me as the admin
    "",  # no Drive
    "",  # Gemini
    "",  # show the plan
]

FAKE = """#!{python}
import json, sys
from pathlib import Path
home = Path({home!r})
name, line = Path(sys.argv[0]).name, " ".join(sys.argv[1:])
with (home / "calls").open("a") as calls:
    calls.write(name + " " + line + "\\n")
for part, code, output in json.loads((home / "rules.json").read_text()):
    if part in name + " " + line:
        print(output)
        sys.exit(code)
"""


class Cloud:
    def __init__(self, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.home = home
        self.monkeypatch = monkeypatch
        self.repo = home / "repo"
        self.env_dir = self.repo / "infra/terraform/environments/dev"
        self.env_dir.mkdir(parents=True)
        shutil.copy(ROOT / "infra/terraform/environments/dev/variables.tf", self.env_dir)
        (self.repo / "scripts").mkdir()
        shutil.copy(ROOT / "scripts/setup_gcp.py", self.repo / "scripts")
        commands = home / "bin"
        commands.mkdir()
        for name in ("gcloud", "terraform"):
            path = commands / name
            path.write_text(FAKE.format(python=sys.executable, home=str(home)))
            path.chmod(0o755)
        monkeypatch.setenv("PATH", str(commands))
        self.rules: list[tuple[str, int, str]] = [
            ("projects list", 0, json.dumps([{"projectId": "my-project", "name": "Mine"}])),
            ("billing projects describe", 0, "True"),
            ("config get-value account", 0, "me@example.com"),
            ("buckets describe", 1, ""),
            ("images describe", 1, ""),
            ("terraform show", 0, json.dumps({"resource_changes": [CREATE_DATABASE]})),
            ("output -raw app_url", 0, "https://tride-1-2-3-4.nip.io"),
        ]

    def run(self, typed: list[str], *rules: tuple[str, int, str]) -> int:
        """Rules given here win over the usual ones."""
        (self.home / "calls").write_text("")
        (self.home / "rules.json").write_text(json.dumps([*rules, *self.rules]))
        spec = importlib.util.spec_from_file_location(
            "setup_gcp", self.repo / "scripts/setup_gcp.py"
        )
        assert spec is not None and spec.loader is not None
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        lines = iter(typed)

        def read_line(_: str = "") -> str:
            line = next(lines, None)
            if line is None:
                raise EOFError
            return line

        self.monkeypatch.setattr("builtins.input", read_line)
        self.monkeypatch.setattr(script.getpass, "getpass", lambda _: 'se"cret${x}\\')
        code = script.main()
        assert next(lines, None) is None, "not every answer was used"
        self.settings = script.parse_tfvars(self.tfvars.read_text())
        return code

    @property
    def tfvars(self) -> Path:
        return self.env_dir / "terraform.tfvars"

    @property
    def calls(self) -> list[str]:
        return (self.home / "calls").read_text().splitlines()

    def called(self, part: str) -> bool:
        return any(part in call for call in self.calls)


@pytest.fixture
def cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Cloud:
    return Cloud(tmp_path, monkeypatch)


def test_first_run_plans_asks_and_then_creates(cloud: Cloud, capsys) -> None:
    assert cloud.run([*FIRST_RUN, "y"]) == 0

    order = [
        "terraform plan",
        "-target=module.artifact_registry",
        "apps/api/cloudbuild.yaml",
        "apps/web/cloudbuild.yaml",
        "apps/parse/cloudbuild.yaml",
        "terraform apply -input=false -auto-approve",
        "run jobs execute migrate",
    ]
    positions = [max(i for i, call in enumerate(cloud.calls) if part in call) for part in order]
    assert positions == sorted(positions)
    builds = [call for call in cloud.calls if "builds submit" in call]
    assert len(builds) == 3
    for build in builds:
        assert "--region=europe-west1" in build
        assert "--substitutions=_REGION=europe-west1" in build
        assert "--project my-project" in build
    assert cloud.settings["iap_allowed_members"] == ["user:me@example.com"]
    assert cloud.settings["iap_oauth_client_secret"] == 'se"cret${x}\\'
    output = capsys.readouterr().out
    assert "about 130 USD a month" in output
    assert 'se"cret' not in output
    assert "https://tride-1-2-3-4.nip.io/mcp" in output


def test_nothing_is_created_without_a_yes(cloud: Cloud) -> None:
    assert cloud.run([*FIRST_RUN, ""]) == 1
    assert cloud.called("terraform plan")
    assert not cloud.called("terraform apply")
    assert not cloud.called("builds submit")


def test_files_with_secrets_are_private_and_the_plan_is_removed(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    assert stat.S_IMODE(cloud.tfvars.stat().st_mode) == 0o600
    assert not (cloud.env_dir / "setup.tfplan").exists()
    assert not (cloud.env_dir / ".setup_gcp_cache.json").exists()


def test_running_again_keeps_settings_that_are_not_asked(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    with cloud.tfvars.open("a") as file:
        file.write('jwt_secret = "keep-me" # mine\ndatabase_tier = "db-custom-8-32768"\n')
        file.write('cloud_gemini_llm_location = "eu"\n')

    # Change the settings, and press Enter for every question.
    cloud.run(["2", *[""] * 11, "n"])

    assert cloud.settings["jwt_secret"] == "keep-me"
    assert cloud.settings["database_tier"] == "db-custom-8-32768"
    assert cloud.settings["cloud_gemini_llm_location"] == "eu"
    assert cloud.settings["iap_oauth_client_id"] == CLIENT_ID


def test_continue_skips_the_questions_and_finished_images(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    assert cloud.run(["", "", "y"], ("images describe", 0, "")) == 0
    assert not cloud.called("builds submit")
    assert cloud.called("run jobs execute migrate")


def test_deleting_needs_more_than_a_yes(cloud: Cloud, capsys) -> None:
    replaced = {**CREATE_DATABASE, "change": {"actions": ["delete", "create"]}}
    rule = ("terraform show", 0, json.dumps({"resource_changes": [replaced]}))
    assert cloud.run([*FIRST_RUN, "y"], rule) == 1
    assert not cloud.called("terraform apply")
    assert replaced["address"] in capsys.readouterr().out


def test_failed_step_stops_the_rest(cloud: Cloud) -> None:
    assert cloud.run([*FIRST_RUN, "y"], ("apps/web/cloudbuild.yaml", 1, "")) == 1
    assert not cloud.called("apps/parse/cloudbuild.yaml")
    assert not cloud.called("run jobs execute migrate")


def test_full_billing_account_is_explained_and_answers_are_saved(cloud: Cloud) -> None:
    accounts = json.dumps([{"name": "billingAccounts/A-B", "displayName": "Main"}])
    with pytest.raises(SystemExit, match="too many projects"):
        cloud.run(
            ["1", "1"],
            ("billing projects describe", 0, "False"),
            ("billing accounts list", 0, accounts),
            ("billing projects link", 1, ""),
        )
    assert not cloud.called("services enable")


def test_new_project_is_created_with_billing(cloud: Cloud) -> None:
    accounts = json.dumps([{"name": "billingAccounts/A-B", "displayName": "Main"}])
    cloud.run(
        ["2", "Bad_ID", "new-project", "1", *FIRST_RUN[1:], "n"],
        ("billing projects describe", 0, "False"),
        ("billing accounts list", 0, accounts),
    )
    assert cloud.called("projects create new-project")
    assert not cloud.called("Bad_ID")
    assert cloud.called("link new-project --billing-account=A-B")
    assert cloud.settings["project_id"] == "new-project"
