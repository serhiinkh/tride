"""The guided cloud setup, run in a copy with fake `gcloud` and `terraform` commands."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import shutil
import stat
import sys
from pathlib import Path

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

ROOT = Path(__file__).resolve().parents[2]
CLIENT_ID = "123-abc.apps.googleusercontent.com"
SECRET = 'se"cret${x}\\'
ENTER = "\r"
CLEAR = "\x15"  # Ctrl+U
# These questions take one key, without Enter.
YES_NO = {"y", "n"}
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
    SECRET,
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
        self.script = script
        answers = iter(typed)

        def type_next(question):
            """Press the keys of one answer, as a person would."""
            keys = next(answers, None)
            assert keys is not None, "more questions than answers"
            pipe.send_text(keys if keys in YES_NO else keys + ENTER)
            # A question that still waits fails the test instead of blocking it.
            return asyncio.run(asyncio.wait_for(question.application.run_async(), timeout=5))

        self.monkeypatch.setattr(script.questionary.Question, "unsafe_ask", type_next)
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            code = script.main()
        assert next(answers, None) is None, "not every answer was used"
        self.settings = script.parse_tfvars(self.tfvars.read_text())
        return code

    @property
    def tfvars(self) -> Path:
        return self.env_dir / "terraform.tfvars"

    @property
    def log(self) -> Path:
        return self.env_dir / "setup.log"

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
    assert cloud.settings["iap_oauth_client_secret"] == SECRET
    output = capsys.readouterr().out
    assert "about 130 USD a month" in output
    assert 'se"cret' not in output
    assert 'se"cret' not in cloud.log.read_text()
    assert "https://tride-1-2-3-4.nip.io/mcp" in output


def test_nothing_is_created_without_a_yes(cloud: Cloud) -> None:
    assert cloud.run([*FIRST_RUN, ""]) == 1
    assert cloud.called("terraform plan")
    assert not cloud.called("terraform apply")
    assert not cloud.called("builds submit")


def test_files_with_secrets_are_private_and_the_plan_is_removed(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    assert stat.S_IMODE(cloud.tfvars.stat().st_mode) == 0o600
    assert stat.S_IMODE(cloud.log.stat().st_mode) == 0o600
    assert not (cloud.env_dir / "setup.tfplan").exists()
    assert not (cloud.env_dir / ".setup_gcp_cache.json").exists()


def test_running_again_keeps_settings_that_are_not_asked(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    with cloud.tfvars.open("a") as file:
        file.write('jwt_secret = "keep-me" # mine\ndatabase_tier = "db-custom-8-32768"\n')
        file.write('cloud_gemini_llm_location = "eu"\n')

    # Change the settings, and press Enter for every question.
    cloud.run(["2", *[""] * 12, "n"])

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
    assert cloud.run([*FIRST_RUN, "yes"], rule) == 1
    assert not cloud.called("terraform apply")
    assert replaced["address"] in capsys.readouterr().out


def test_every_size_shows_its_price_and_differences(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    output = capsys.readouterr().out
    for size in cloud.script.SIZES:
        assert f"{size['database_price']} USD" in output
    assert [cloud.script.monthly_price(size) for size in cloud.script.SIZES] == [55, 130, 235]


def test_terraform_error_is_shown_with_its_details(cloud: Cloud, capsys) -> None:
    events = [
        {"@message": "Plan: 1 to add", "@level": "info", "type": "change_summary"},
        {
            "@message": "Error: Quota exceeded",
            "@level": "error",
            "type": "diagnostic",
            "diagnostic": {"detail": "Limit [5] reached in europe-west1."},
        },
    ]
    output = "\n".join(json.dumps(event) for event in events)
    assert cloud.run([*FIRST_RUN, "y"], ("terraform apply", 1, output)) == 1
    shown = capsys.readouterr().out
    assert "Quota exceeded" in shown
    assert "Limit [5] reached" in shown
    assert not cloud.called("builds submit")


def test_failed_step_stops_the_rest(cloud: Cloud) -> None:
    assert cloud.run([*FIRST_RUN, "y"], ("apps/web/cloudbuild.yaml", 1, "")) == 1
    assert not cloud.called("apps/parse/cloudbuild.yaml")
    assert not cloud.called("run jobs execute migrate")


def test_full_billing_account_is_explained_and_answers_are_saved(cloud: Cloud) -> None:
    accounts = json.dumps([{"name": "billingAccounts/A-B", "displayName": "Main"}])
    with pytest.raises(SystemExit, match="too many projects"):
        cloud.run(
            ["1", ""],
            ("billing projects describe", 0, "False"),
            ("billing accounts list", 0, accounts),
            ("billing projects link", 1, ""),
        )
    assert not cloud.called("services enable")


def test_new_project_is_created_with_billing(cloud: Cloud) -> None:
    accounts = json.dumps([{"name": "billingAccounts/A-B", "displayName": "Main"}])
    cloud.run(
        ["2", f"Bad_ID{ENTER}{CLEAR}new-project", "1", *FIRST_RUN[1:], "n"],
        ("billing projects describe", 0, "False"),
        ("billing accounts list", 0, accounts),
    )
    assert cloud.called("projects create new-project")
    assert not cloud.called("Bad_ID")
    assert cloud.called("link new-project --billing-account=A-B")
    assert cloud.settings["project_id"] == "new-project"
