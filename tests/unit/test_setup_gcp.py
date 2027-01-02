"""The guided cloud setup, run in a copy with fake `gcloud` and `terraform` commands."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from engine.config import Settings
from engine.model_choice import choose_model

ROOT = Path(__file__).resolve().parents[2]
CLIENT_ID = "123-abc.apps.googleusercontent.com"
SECRET = 'se"cret${x}\\'
ENTER = "\r"
CLEAR = "\x15"  # Ctrl+U
DOWN = "\x1b[B"
SPACE = " "
ESC = "\x1b"
# These questions take one key, without Enter.
ONE_KEY = {"y", "n", ESC}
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
    "",  # free address
    CLIENT_ID,
    SECRET,
    "",  # me
    "",  # me as the admin
    "",  # Gemini for answers
    "",  # and for documents
    "",  # and for decisions
    "",  # show the plan
]

FAKE = """#!{python}
import json, sys
from pathlib import Path
home = Path({home!r})
name, line = Path(sys.argv[0]).name, " ".join(sys.argv[1:])
with (home / "calls").open("a") as calls:
    calls.write(name + " " + line + "\\n")
if "--data-file=-" in line:
    with (home / "stored").open("a") as stored:
        stored.write(json.dumps([sys.argv[4], sys.stdin.read()]) + "\\n")
for part, code, output in json.loads((home / "rules.json").read_text()):
    if part in name + " " + line:
        # Secret Manager gives the exact value, without a line end.
        end = "" if "versions access" in line else "\\n"
        print(output, end=end, file=sys.stderr if code else sys.stdout)
        sys.exit(code)
"""


def _models() -> dict:
    """The models that the script offers."""
    spec = importlib.util.spec_from_file_location("offered", ROOT / "scripts/setup_gcp.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script.MODELS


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
            ("storage ls", 1, "ERROR: gs://my-project-terraform-state not found: 404."),
            ("buckets describe", 1, ""),
            ("images describe", 1, ""),
            ("secrets versions list", 1, "ERROR: NOT_FOUND: Secret not found."),
            ("secrets versions add", 0, "projects/1/secrets/name/versions/1"),
            ("terraform show", 0, json.dumps({"resource_changes": [CREATE_DATABASE]})),
            ("output -raw app_url", 0, "https://tride-1-2-3-4.nip.io"),
        ]

    def run(self, typed: list[str], *rules: tuple[str, int, str], version: str = "") -> int:
        """Rules given here win over the usual ones."""
        (self.home / "calls").write_text("")
        (self.home / "stored").write_text("")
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
            pipe.send_text(keys if keys in ONE_KEY else keys + ENTER)
            # A question that still waits fails the test instead of blocking it.
            return asyncio.run(asyncio.wait_for(question.application.run_async(), timeout=5))

        self.monkeypatch.setattr(script.questionary.Question, "unsafe_ask", type_next)
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            code = script.main(version)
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

    @property
    def stored(self) -> dict[str, str]:
        """What went to Secret Manager in the last run."""
        return dict(map(json.loads, (self.home / "stored").read_text().splitlines()))

    def called(self, part: str) -> bool:
        return any(part in call for call in self.calls)


@pytest.fixture
def cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Cloud:
    return Cloud(tmp_path, monkeypatch)


# In the settings of a running setup: another database size, apply, and save.
OTHER_SIZE = ["5", DOWN, "7", ""]


def test_first_run_plans_asks_and_then_creates(cloud: Cloud, capsys) -> None:
    assert cloud.run([*FIRST_RUN, "y"]) == 0

    order = [
        "-target=module.artifact_registry",
        "apps/api/cloudbuild.yaml",
        "apps/web/cloudbuild.yaml",
        "apps/parse/cloudbuild.yaml",
        "terraform apply -input=false",
        "run jobs execute migrate",
    ]
    positions = [max(i for i, call in enumerate(cloud.calls) if part in call) for part in order]
    assert positions == sorted(positions)
    first_plan = next(i for i, call in enumerate(cloud.calls) if "terraform plan" in call)
    first_apply = next(i for i, call in enumerate(cloud.calls) if "terraform apply" in call)
    assert first_plan < first_apply
    builds = [call for call in cloud.calls if "builds submit" in call]
    assert len(builds) == 3
    for build in builds:
        assert "--region=europe-west1" in build
        assert "--substitutions=_REGION=europe-west1" in build
        assert "--project my-project" in build
        assert ("_COMMIT=" in build) is ("apps/api/" in build)
    assert cloud.settings["iap_allowed_members"] == ["user:me@example.com"]
    assert cloud.settings["iap_oauth_client_secret_version"] == "1"
    assert cloud.stored["iap-oauth-client-secret"] == SECRET
    assert len(cloud.stored["jwt-secret"]) == len(cloud.stored["connector-token-secret"]) == 64
    assert cloud.stored["jwt-secret"] != cloud.stored["connector-token-secret"]
    assert not any('se"cret' in call for call in cloud.calls)
    assert cloud.called("secrets create jwt-secret --replication-policy=user-managed")
    assert cloud.called("--locations=europe-west1")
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

    # Open every setting and press Enter for each question, then change one.
    same = ["1", "", "", "2", "", "", *(key for part in "34567" for key in (part, ""))]
    cloud.run(["2", *same, "1", f"{CLEAR}domain:example.com", "", "8", "", "n"])

    # A secret written into the file by hand goes to Secret Manager.
    assert "jwt_secret" not in cloud.settings
    assert cloud.stored["jwt-secret"] == "keep-me"
    assert cloud.settings["database_tier"] == "db-custom-8-32768"
    assert cloud.settings["cloud_gemini_llm_location"] == "eu"
    assert cloud.settings["iap_oauth_client_id"] == CLIENT_ID
    assert cloud.settings["deletion_protection"] is True


def test_continue_skips_the_questions_and_finished_images(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    assert cloud.run(["", "", "y"], ("images describe", 0, "")) == 0
    assert not cloud.called("builds submit")
    assert cloud.called("run jobs execute migrate")


def test_deleting_data_is_never_possible(cloud: Cloud, capsys) -> None:
    replaced = {**CREATE_DATABASE, "change": {"actions": ["delete", "create"]}}
    rule = ("terraform show", 0, json.dumps({"resource_changes": [replaced]}))
    # It stops without asking.
    assert cloud.run(FIRST_RUN, rule) == 1
    assert not cloud.called("terraform apply")
    assert replaced["address"] in capsys.readouterr().out


def test_a_new_domain_replaces_the_certificate_after_a_normal_yes(cloud: Cloud) -> None:
    certificate = {
        "mode": "managed",
        "type": "google_compute_managed_ssl_certificate",
        "address": "google_compute_managed_ssl_certificate.cert",
        "change": {"actions": ["create", "delete"]},
    }
    rule = ("terraform show", 0, json.dumps({"resource_changes": [certificate]}))
    assert cloud.run([*FIRST_RUN, "y"], rule) == 0
    assert cloud.called("terraform apply")


SERVICE = {
    "mode": "managed",
    "type": "google_cloud_run_v2_service",
    "address": "module.web.google_cloud_run_v2_service.this",
    "change": {"actions": ["delete", "create"]},
}


def test_deleting_anything_else_needs_more_than_a_yes(cloud: Cloud) -> None:
    rule = ("terraform show", 0, json.dumps({"resource_changes": [SERVICE]}))
    assert cloud.run([*FIRST_RUN, "yes"], rule) == 1
    assert not cloud.called("terraform apply")
    assert cloud.run(["", "", "delete"], rule) == 0


def test_a_later_plan_cannot_delete_more_than_approved(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    script = cloud.script
    plan = {"create": {}, "update": [], "delete": [SERVICE["address"]], "data": []}
    cloud.monkeypatch.setattr(script, "make_plan", lambda options=None: plan)
    cloud.monkeypatch.setattr(script.Step, "run", lambda self: True)
    assert script.ApplyStep("Apply", set()).run() is False
    assert SERVICE["address"] in capsys.readouterr().out
    assert script.ApplyStep("Apply", {SERVICE["address"]}).run() is True


def running(settings: str, images: str = "") -> list[tuple[str, int, str]]:
    folder = "gs://my-project-terraform-state/dev/"
    return [
        ("storage ls", 0, f"{folder}default.tfstate\n{folder}settings.tfvars"),
        ("storage cat", 0, settings),
        ("run services list", 0, images),
    ]


RUNNING = f"""
project_id = "my-project"
region = "europe-west4"
database_tier = "db-custom-8-32768"
database_high_availability = false
deletion_protection = true
app_domain = "tride.example.com"
iap_oauth_client_id = "{CLIENT_ID}"
iap_oauth_client_secret = "old"
iap_allowed_members = ["user:me@example.com", "user:anna@example.com"]
bootstrap_admin_email = "me@example.com"
google_drive_client_id = "drive-id"
google_drive_client_secret = "drive-secret"
connector_token_secret = "keep-me"
"""


def test_new_computer_starts_from_the_running_setup(cloud: Cloud, capsys) -> None:
    # Only Enter: nothing about the running setup may change, and the region is not asked.
    assert cloud.run(["1", *[""] * 13, "y"], *running(RUNNING)) == 0
    assert "No settings changed." in capsys.readouterr().out
    before = cloud.script.parse_tfvars(RUNNING)
    settings = {key: value for key, value in before.items() if not key.endswith("_secret")}
    assert {key: cloud.settings[key] for key in settings} == settings
    assert cloud.called("dev/settings.tfvars")


def test_turning_off_parts_in_use_needs_a_second_answer(cloud: Cloud, capsys) -> None:
    # No, and then Enter for "Turn off?", for the domain and for Drive.
    typed = ["1", "", "n", "", "", "n", "", *[""] * 8, "n"]
    cloud.run(typed, *running(RUNNING))
    assert cloud.settings["app_domain"] == "tride.example.com"
    assert cloud.settings["google_drive_client_id"] == "drive-id"
    output = " ".join(capsys.readouterr().out.split())
    assert "all links to it stop working" in output
    assert "stop syncing" in output


def test_a_new_setup_does_not_ask_about_drive(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    output = " ".join(capsys.readouterr().out.split())
    assert "Keep the Google Drive client" not in output
    assert "Google Drive" not in output[output.index("Your setup") :].split("╰")[0]
    assert not cloud.settings.get("google_drive_client_id")


def test_changes_are_listed_without_secrets_and_can_be_refused(cloud: Cloud, capsys) -> None:
    typed = ["1", "", "", "", "n", "y", *[""] * 7, "n"]
    with pytest.raises(FileNotFoundError):  # No settings were written.
        cloud.run(typed, *running(RUNNING))
    output = capsys.readouterr().out
    assert "google_drive_client_id" in output
    assert "drive-secret" not in output
    assert "Nothing was changed" in output


def test_running_setup_wins_over_old_settings_on_this_computer(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    cloud.run(["", "", "", "n"], *running(RUNNING))
    assert cloud.settings["region"] == "europe-west4"
    assert "user:anna@example.com" in cloud.settings["iap_allowed_members"]


def test_unclear_answer_is_not_taken_as_a_new_setup(cloud: Cloud) -> None:
    with pytest.raises(SystemExit, match="Cannot check"):
        cloud.run(["1"], ("storage ls", 1, "403 permission denied"))
    assert not cloud.tfvars.exists()


def test_another_project_keeps_the_settings_of_the_first(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    projects = json.dumps([{"projectId": "second-project", "name": "Second"}])
    cloud.run(["3", *FIRST_RUN, "n"], ("projects list", 0, projects))
    assert cloud.settings["project_id"] == "second-project"
    kept = cloud.script.parse_tfvars((cloud.env_dir / "my-project.tfvars").read_text())
    assert kept["project_id"] == "my-project"
    assert kept["iap_oauth_client_secret_version"] == "1"


def test_every_size_shows_its_price_and_differences(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    output = capsys.readouterr().out
    assert "…" not in output  # The table fits in a window of 80 characters.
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


def test_new_code_reaches_a_running_setup_after_the_database(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    old = "\n".join(f"{name}\told-image" for name in ("api", "agents", "worker", "web", "parse"))
    rules = [
        *running(cloud.tfvars.read_text(), old),
        ("run jobs list", 0, "migrate\told-image\ncheck-model\told-image"),
        ("terraform show", 0, json.dumps({"resource_changes": []})),
    ]
    assert cloud.run(["", "", "y"], *rules) == 0
    order = [
        "builds submit --config=apps/api/",
        "builds submit --config=apps/web/",
        "builds submit --config=apps/parse/",
        "terraform apply",
        "jobs update migrate --image=",
        "jobs update check-model --image=",
        "jobs execute migrate",
        "services update api --image=",
        "services update web --image=",
    ]
    positions = [max(i for i, call in enumerate(cloud.calls) if part in call) for part in order]
    assert positions == sorted(positions)
    tag = cloud.script.source_tag("api")
    assert cloud.called(f"_TAG={tag}")
    for name in ("api", "agents", "worker"):
        assert cloud.called(f"services update {name} --image=") and cloud.called(f"/api:{tag}")
    output = capsys.readouterr().out
    assert "New version for: api, agents, worker, parse, web\n\nFrom this folder:" in output


def test_nothing_is_built_or_switched_without_new_code(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    script_tags = {}
    for name, app in cloud.script.SERVICE_IMAGES.items():
        tag = cloud.script.source_tag(app)
        script_tags[name] = cloud.script.image_name(app, tag, "my-project", "europe-west1")
    images = "\n".join(f"{name}\t{image}" for name, image in script_tags.items())
    rules = [*running(cloud.tfvars.read_text(), images), ("images describe", 0, "")]
    assert cloud.run(["", "", "y"], *rules) == 0
    assert not cloud.called("builds submit")
    assert not cloud.called("services update")
    assert cloud.called("jobs execute migrate")


def test_an_unknown_running_version_stops_the_setup(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    rules = [("run services list", 1, "ERROR"), *running(cloud.tfvars.read_text())]
    with pytest.raises(SystemExit, match="Nothing was changed"):
        cloud.run(["", ""], *rules)
    assert not cloud.called("terraform apply")


def test_the_tag_changes_only_with_the_code_of_that_app(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    tags = {app: cloud.script.source_tag(app) for app in cloud.script.IMAGE_SOURCES}
    for path in ("apps/web/src/App.tsx", "apps/web/dist/app.js", "apps/api/src/__pycache__/a.pyc"):
        (cloud.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (cloud.repo / path).write_text("changed")
    after = {app: cloud.script.source_tag(app) for app in cloud.script.IMAGE_SOURCES}
    assert {app for app in tags if tags[app] != after[app]} == {"web"}


@pytest.mark.parametrize("resource", ["database", "service"])
def test_an_update_does_not_show_the_price(cloud: Cloud, capsys, resource: str) -> None:
    cloud.run([*FIRST_RUN, "n"])
    assert "Google Cloud infrastructure:" in capsys.readouterr().out
    change = {**(CREATE_DATABASE if resource == "database" else SERVICE)}
    change["change"] = {"actions": ["update"]}
    rules = [
        *running(cloud.tfvars.read_text()),
        ("terraform show", 0, json.dumps({"resource_changes": [change]})),
    ]
    cloud.run(["", "", "n"], *rules)
    assert "Google Cloud infrastructure:" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("parent", "audience", "company"),
    [
        ("organization", "Choose Internal", "domain:example.com (recommended)"),
        ("folder", "Choose Internal", "domain:example.com (recommended)"),
        ("", "Choose External", "domain:example.com"),
    ],
)
def test_the_app_type_follows_the_organization(
    cloud: Cloud, capsys, parent: str, audience: str, company: str
) -> None:
    cloud.run([*FIRST_RUN, "n"], ("--format=value(parent.type)", 0, parent))
    output = capsys.readouterr().out
    assert audience in output
    assert company in output
    assert ("(recommended)" in output.split("6 of 7")[1].split("7 of 7")[0]) is bool(parent)


def test_gmail_is_not_a_company(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    assert cloud.script.to_member("domain:gmail.com") == ""
    assert cloud.script.to_member("domain:example.com") == "domain:example.com"
    assert cloud.script.to_member("anna@gmail.com") == "user:anna@gmail.com"


def test_gmail_is_not_recommended_as_the_company(cloud: Cloud, capsys) -> None:
    cloud.run(
        [*FIRST_RUN, "n"],
        ("config get-value account", 0, "me@gmail.com"),
        ("--format=value(parent.type)", 0, "organization"),
    )
    output = capsys.readouterr().out
    assert "domain:gmail.com" not in output
    assert "domain:example.com (recommended)" in output


def services(cloud: Cloud, *, old: str = "") -> str:
    lines = []
    for name, app in cloud.script.SERVICE_IMAGES.items():
        tag = "old" if name == old else cloud.script.source_tag(app)
        lines.append(f"{name}\t{cloud.script.image_name(app, tag, 'my-project', 'europe-west1')}")
    return "\n".join(lines)


@pytest.mark.parametrize(
    ("case", "text", "option"),
    [
        ("new code", "Tride is installed in my-project", "Update to the code in this folder"),
        ("same code", "the same code already runs", "Run diagnostics"),
        ("a service is missing", "is not finished", "Continue installation"),
        ("database failed", "is not finished", "Continue installation"),
        ("cloud run is off", "is not finished", "Continue installation"),
        ("no answer", "Could not check", "Continue with these settings"),
    ],
)
def test_the_menu_knows_if_tride_is_installed(
    cloud: Cloud, capsys, case: str, text: str, option: str
) -> None:
    cloud.run([*FIRST_RUN, "n"])
    capsys.readouterr()
    images = services(cloud, old="web" if case == "new code" else "")
    if case == "a service is missing":
        images = images.rpartition("\n")[0]
    listed = {
        "cloud run is off": ("run services list", 1, "reason: SERVICE_DISABLED"),
        "no answer": ("run services list", 1, "PERMISSION_DENIED"),
    }.get(case, ("run services list", 0, images))
    result = "FAILED" if case == "database failed" else "SUCCEEDED"
    cloud.rules = [listed, ("run jobs list", 0, f"migrate\tEXECUTION_{result}"), *cloud.rules]
    (cloud.home / "rules.json").write_text(json.dumps(cloud.rules))
    options: list[str] = []
    cloud.monkeypatch.setattr(
        cloud.script, "choose", lambda label, shown, default: options.extend(shown) or 0
    )

    choice, installed = cloud.script.ask_what_now(cloud.settings)

    assert choice == ("check" if case == "same code" else "continue")
    assert installed is case.endswith("code")
    assert text in " ".join(capsys.readouterr().out.split())
    assert options[0].startswith(option)
    assert options[-2:] == ["Change settings", "Set up another project"]
    assert ("Run diagnostics" in options) is installed


def test_an_update_does_not_announce_a_new_admin(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    rules = [
        ("run jobs list", 0, "migrate\tEXECUTION_SUCCEEDED"),
        *running(cloud.tfvars.read_text(), services(cloud)),
        ("images describe", 0, ""),
    ]
    capsys.readouterr()
    assert cloud.run(["2", *OTHER_SIZE, "y"], *rules) == 0
    output = capsys.readouterr().out
    assert "Tride is up to date." in output
    assert "becomes the admin" not in output


def test_an_unfinished_installation_shows_the_price_of_a_new_database(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    capsys.readouterr()
    cloud.run(["", "", "n"], *running(cloud.tfvars.read_text()))
    assert "Google Cloud infrastructure:" in capsys.readouterr().out


def use_server(cloud: Cloud, server: Path) -> None:
    """Git asks this folder instead of GitHub."""
    cloud.monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    cloud.monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{server}.insteadOf")
    cloud.monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://github.com/serhiinkh/tride")


@pytest.fixture
def history(cloud: Cloud) -> list[dict]:
    """Three commits of a real Git folder, the oldest first."""
    git = shutil.which("git", path="/usr/bin:/usr/local/bin:/opt/homebrew/bin")
    assert git is not None
    (cloud.home / "bin/git").symlink_to(git)
    use_server(cloud, cloud.home / "no-server")
    cloud.run([*FIRST_RUN, "n"])
    author = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
    author += ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
    subprocess.run([git, "init", "-q"], cwd=cloud.repo, check=True)
    versions = []
    for title in ("one", "two", "three [bold]"):
        (cloud.repo / "code.txt").write_text(title)
        subprocess.run([git, "add", "code.txt"], cwd=cloud.repo, check=True)
        subprocess.run([git, *author, "commit", "-qm", title], cwd=cloud.repo, check=True)
        versions.append(cloud.script.folder_version())
    return versions


@pytest.fixture
def published(cloud: Cloud, history: list[dict], tmp_path: Path) -> list[dict]:
    """The three commits on GitHub: release 0.1.0, its candidate, and candidate 0.2.0-rc.1."""
    server = tmp_path / "server"
    subprocess.run(["git", "clone", "-q", "--bare", str(cloud.repo), str(server)], check=True)
    for tag, version in (
        ("v0.1.0-rc.2", history[1]),
        ("v0.1.0", history[1]),
        ("v0.1.0-test.1", history[0]),
        ("v0.2.0-rc.1", history[2]),
    ):
        subprocess.run(["git", "tag", tag, version["commit"]], cwd=server, check=True)
    use_server(cloud, server)
    return history


def go_to(cloud: Cloud, version: dict) -> None:
    subprocess.run(["git", "checkout", "-q", version["commit"]], cwd=cloud.repo, check=True)


def test_only_a_newer_release_is_offered(cloud: Cloud, published: list[dict]) -> None:
    one, two, three = published

    def newest_release(installed: dict | None) -> str:
        script = cloud.script
        return script.newest_release(
            script.published_versions(), installed, script.folder_version()
        )

    assert newest_release(None) == ""  # Not known, but the folder is newer.
    assert newest_release(one) == "v0.1.0"  # The folder is newer, the setup is not.
    go_to(cloud, two)
    subprocess.run(["git", "tag", "v0.1.0"], cwd=cloud.repo, check=True)
    assert newest_release(one) == ""  # The menu offers the folder.
    go_to(cloud, one)
    assert newest_release(one) == "v0.1.0"
    assert newest_release(three) == ""  # The installed version is newer.
    use_server(cloud, cloud.home / "no-server")
    assert newest_release(one) == ""  # No answer.


def test_the_menu_offers_a_new_release_first(cloud: Cloud, published: list[dict]) -> None:
    go_to(cloud, published[0])
    rules = [
        ("version.json", 0, json.dumps(published[0])),
        ("run services list", 0, services(cloud)),
        ("run jobs list", 0, "migrate\tEXECUTION_SUCCEEDED"),
    ]
    (cloud.home / "rules.json").write_text(json.dumps(rules))
    options: list[str] = []
    cloud.monkeypatch.setattr(
        cloud.script, "choose", lambda label, shown, default: options.extend(shown) or 0
    )
    assert cloud.script.ask_what_now(cloud.settings)[0] == "v0.1.0"
    assert options[0] == "Update to version 0.1.0"


@pytest.mark.parametrize(
    ("case", "first"),
    [
        ("a published version", "Update to version 0.1.0"),
        ("the installed version", "Run diagnostics"),
        ("other code", "Run diagnostics"),
        ("other code after an old release", "Update to version 0.1.0"),
        ("other Terraform files", "Update to the code in this folder"),
    ],
)
def test_a_version_with_the_same_images_is_offered(
    cloud: Cloud, published: list[dict], capsys, case: str, first: str
) -> None:
    git = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com"]
    git += ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
    installed = published[0]
    if case.startswith("other"):
        name = "infra/new.tf" if "Terraform" in case else "other.txt"
        (cloud.repo / name).write_text("new")
        subprocess.run(["git", "add", name], cwd=cloud.repo, check=True)
        subprocess.run([*git, "commit", "-qm", "four"], cwd=cloud.repo, check=True)
        installed = published[0 if "old release" in case else 2]
    else:
        subprocess.run(["git", "tag", "v0.1.0", published[1]["commit"]], cwd=cloud.repo, check=True)
        go_to(cloud, published[1])
        if case == "the installed version":
            installed = published[1]
    rules = [
        ("version.json", 0, json.dumps(installed)),
        ("run services list", 0, services(cloud)),
        ("run jobs list", 0, "migrate\tEXECUTION_SUCCEEDED"),
    ]
    (cloud.home / "rules.json").write_text(json.dumps(rules))
    options: list[str] = []
    cloud.monkeypatch.setattr(
        cloud.script, "choose", lambda label, shown, default: options.extend(shown) or 0
    )
    capsys.readouterr()
    cloud.script.ask_what_now(cloud.settings)
    assert options[0].startswith(first)
    output = " ".join(capsys.readouterr().out.split())
    setup_only = case in ("a published version", "other Terraform files")
    assert ("only the setup files" in output) is setup_only
    assert ("nothing from this folder" in output) is case.startswith("other code")
    announced = case in ("a published version", "other code after an old release")
    assert ("Tride 0.1.0 is available. You have" in output) is announced
    assert ("/releases/tag/v0.1.0" in output) is announced


@pytest.mark.parametrize(
    ("keys", "expected"), [("", "continue"), (DOWN, "v0.2.0-rc.1"), (DOWN * 2, "v0.1.0")]
)
def test_every_version_can_be_chosen(
    cloud: Cloud, published: list[dict], capsys, keys: str, expected: str
) -> None:
    go_to(cloud, published[0])
    script = cloud.script
    versions = script.published_versions()
    assert list(versions) == ["v0.2.0-rc.1", "v0.1.0", "v0.1.0-rc.2"]
    installed = {**published[1], "name": "0.1.0"}
    shown: list[str] = []
    select = script.questionary.select

    def record(label, choices, **options):
        shown.extend("".join(text for _, text in choice.title) for choice in choices)
        return select(label, choices=choices, **options)

    cloud.monkeypatch.setattr(script.questionary, "select", record)
    cloud.monkeypatch.setattr(
        script.questionary.Question,
        "unsafe_ask",
        lambda question: asyncio.run(asyncio.wait_for(question.application.run_async(), 5)),
    )
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        pipe.send_text(keys + ENTER)
        assert script.ask_version(versions, installed, script.folder_version()) == expected
        pipe.send_text(ESC)
        assert script.ask_version(versions, installed, script.folder_version()) == ""
    assert shown[:4] == [
        f"1) The code in this folder ({published[0]['commit'][:7]})",
        "2) 0.2.0-rc.1  release candidate, for testing",
        "3) 0.1.0  installed",
        "4) 0.1.0-rc.2  release candidate, for testing",
    ]


def test_the_version_in_the_folder_is_listed_once(cloud: Cloud, published: list[dict]) -> None:
    script = cloud.script
    shown: list[str] = []

    class Stop(Exception):
        pass

    def record(label, choices, **options):
        shown.extend("".join(text for _, text in choice.title) for choice in choices)
        raise Stop

    cloud.monkeypatch.setattr(script.questionary, "select", record)
    folder = {**published[2], "name": "0.2.0-rc.1"}
    with pytest.raises(Stop):
        script.ask_version(script.published_versions(), None, folder)
    assert shown[0] == "1) 0.2.0-rc.1  release candidate, for testing  in this folder"
    assert len(shown) == 3


def test_the_last_line_names_the_installed_version(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    old = {"commit": "a" * 40, "name": "0.1.0-rc.1"}
    new = {"commit": "b" * 40, "name": "0.1.0-rc.2", "local_changes": False}
    capsys.readouterr()
    for previous, version, expected in (
        (old, new, "✓ Tride was updated from 0.1.0-rc.1 to 0.1.0-rc.2."),
        (None, new, "✓ Tride 0.1.0-rc.2 is installed."),
        (new, new, "Tride is up to date. Installed version: 0.1.0-rc.2"),
        (
            old,
            {"commit": "c" * 40, "local_changes": False},
            "✓ Tride was updated from 0.1.0-rc.1 to ccccccc.",
        ),
        (old, None, "Tride is up to date."),
    ):
        cloud.script.show_installed(previous, version)
        assert capsys.readouterr().out.strip() == expected


def test_a_candidate_in_the_folder_is_not_announced(
    cloud: Cloud, published: list[dict], capsys
) -> None:
    subprocess.run(["git", "tag", "v0.2.0-rc.1"], cwd=cloud.repo, check=True)
    rules = [
        ("version.json", 0, json.dumps(published[1])),
        ("run services list", 0, services(cloud)),
        ("run jobs list", 0, "migrate\tEXECUTION_SUCCEEDED"),
    ]
    (cloud.home / "rules.json").write_text(json.dumps(rules))
    options: list[str] = []
    cloud.monkeypatch.setattr(
        cloud.script, "choose", lambda label, shown, default: options.extend(shown) or 0
    )
    capsys.readouterr()
    cloud.script.ask_what_now(cloud.settings)
    assert options[0] == "Update to version 0.2.0-rc.1"
    assert "is available" not in capsys.readouterr().out


def test_the_last_line_says_if_tride_went_back(cloud: Cloud, history: list[dict], capsys) -> None:
    one, _, three = history
    names = one["commit"][:7], three["commit"][:7]
    capsys.readouterr()
    cloud.script.show_installed(three, one)
    assert f"✓ Tride went back from {names[1]} to {names[0]}." in capsys.readouterr().out
    cloud.script.show_installed(one, three)
    assert f"✓ Tride was updated from {names[0]} to {names[1]}." in capsys.readouterr().out


class Started(Exception):
    pass


def switch(cloud: Cloud, version: str, answer: bool = True) -> None:
    def start(*command) -> None:
        raise Started(command)

    cloud.monkeypatch.setattr(cloud.script.os, "execvp", start)
    cloud.monkeypatch.setattr(cloud.script.os, "chdir", lambda folder: None)
    cloud.monkeypatch.setattr(cloud.script, "yes_no", lambda label, default: answer)
    cloud.script.use_version(version)


def test_a_named_version_switches_the_folder_and_keeps_the_settings(
    cloud: Cloud, published: list[dict]
) -> None:
    before = cloud.tfvars.read_text()
    with pytest.raises(Started) as started:
        switch(cloud, "0.1.0")
    # The version goes on with its plan.
    assert started.value.args[0][1][-2:] == ["scripts/setup_gcp.py", "0.1.0"]
    folder = cloud.script.folder_version()
    assert (folder["commit"], folder["name"]) == (published[1]["commit"], "0.1.0")
    assert cloud.tfvars.read_text() == before
    switch(cloud, "0.1.0")  # Already there, so the setup goes on.
    with pytest.raises(Started):
        switch(cloud, "0.2.0-rc.1")
    assert cloud.script.folder_version()["name"] == "0.2.0-rc.1"


@pytest.mark.parametrize("policy", ["ALWAYS", "NEVER"])
def test_a_named_version_goes_directly_to_its_plan(
    cloud: Cloud, published: list[dict], capsys, policy: str
) -> None:
    rules = [
        ("version.json", 0, json.dumps({**published[1], "name": "0.1.0"})),
        ("value(settings.activationPolicy)", 0, policy),
        *update_rules(cloud),
    ]
    capsys.readouterr()
    # The only question is if the changes are applied.
    assert cloud.run(["n"], *rules, version="0.2.0-rc.1") == 1
    output = capsys.readouterr().out
    assert "Version 0.2.0-rc.1 for my-project (europe-west1). Installed now: 0.1.0." in output
    assert ("The database is paused" in output) is (policy == "NEVER")
    assert "New version for: web" in output
    assert not cloud.called("terraform apply")
    assert cloud.run(["y"], *rules, version="v0.2.0-rc.1") == 0
    assert cloud.called("services update web")
    assert "✓ Tride was updated from 0.1.0 to 0.2.0-rc.1." in capsys.readouterr().out


def test_a_named_version_shows_the_menu_if_the_state_is_unknown(
    cloud: Cloud, published: list[dict], capsys
) -> None:
    rules = [
        ("run services list", 1, "PERMISSION_DENIED"),
        *running(cloud.tfvars.read_text()),
    ]
    capsys.readouterr()
    with pytest.raises(SystemExit, match="Nothing was changed"):
        cloud.run([""], *rules, version="0.2.0-rc.1")
    assert "Could not check if Tride is installed there." in capsys.readouterr().out


@pytest.mark.parametrize(
    ("version", "edited", "answer", "reason"),
    [
        ("0.9.0", False, True, "Could not get version"),
        ("main", False, True, "not a version"),
        ("0.1.0", True, True, "Commit or undo"),
        ("0.2.0-rc.1", True, True, "Commit or undo"),  # The same commit, with changes.
        ("0.1.0", False, False, "Nothing was changed"),
    ],
)
def test_a_version_that_cannot_be_used_changes_nothing(
    cloud: Cloud, published: list[dict], version: str, edited: bool, answer: bool, reason: str
) -> None:
    if edited:
        (cloud.repo / "code.txt").write_text("edited")
    with pytest.raises(SystemExit, match=reason):
        switch(cloud, version, answer)
    folder = cloud.script.folder_version()
    assert (folder["commit"], folder["local_changes"]) == (published[2]["commit"], edited)


def test_the_menu_compares_both_versions(cloud: Cloud, history: list[dict], capsys) -> None:
    script = cloud.script
    one, _, three = history
    assert [version["title"] for version in history] == ["one", "two", "three [bold]"]
    assert script.compare_versions(one, three) == ("Your folder is newer by 2 changes", False)
    assert script.compare_versions(three, one) == ("Your folder is older by 2 changes", True)
    assert script.compare_versions(three, three) == ("Same version", False)
    unknown = {**one, "commit": "a" * 40}
    assert "not in this folder" in script.compare_versions(unknown, three)[0]
    (cloud.repo / "code.txt").write_text("edited")
    edited = script.folder_version()
    assert script.compare_versions(three, edited)[0] == "Same version, with local changes"

    capsys.readouterr()
    script.show_versions(one, three, "2026-12-27", "Your folder is newer by 2 changes", "web")
    output = capsys.readouterr().out
    assert one["commit"][:7] in output
    assert "three [bold]" in output
    assert "newer by 2 changes" in output


def test_an_older_folder_is_not_the_first_choice(cloud: Cloud, history: list[dict], capsys) -> None:
    newest = history[-1]
    git = ["git", "checkout", "-q", history[0]["commit"]]
    subprocess.run(git, cwd=cloud.repo, check=True)
    rules = [
        ("version.json", 0, json.dumps(newest)),
        ("run services list", 0, services(cloud, old="web")),
        ("run jobs list", 0, "migrate\tEXECUTION_SUCCEEDED"),
    ]
    (cloud.home / "rules.json").write_text(json.dumps(rules))
    options: list[str] = []
    cloud.monkeypatch.setattr(
        cloud.script, "choose", lambda label, shown, default: options.extend(shown) or 0
    )
    assert cloud.script.ask_what_now(cloud.settings)[:2] == ("check", True)
    assert options[2] == f"Go back to the code in this folder ({history[0]['commit'][:7]})"
    assert "older by 2 changes" in capsys.readouterr().out
    cloud.monkeypatch.setattr(cloud.script, "choose", lambda label, shown, default: 2)
    assert cloud.script.ask_what_now(cloud.settings)[:2] == ("continue", True)


def test_the_version_is_saved_only_after_a_finished_update(cloud: Cloud) -> None:
    assert cloud.run([*FIRST_RUN, "y"], ("run jobs execute", 1, "")) == 1
    assert not cloud.called("storage cp - ")
    assert cloud.run(["", "", "y"]) == 0
    assert cloud.called("storage cp - gs://my-project-terraform-state/dev/version.json")


@pytest.mark.parametrize("text", ["", "{}", "[]", "not json", '{"commit": "--all"}'])
def test_an_unreadable_version_is_unknown(cloud: Cloud, text: str) -> None:
    cloud.run([*FIRST_RUN, "n"])
    (cloud.home / "rules.json").write_text(json.dumps([("storage cat", 0, text)]))
    assert cloud.script.installed_version("my-project") is None


@pytest.mark.parametrize(
    ("tier", "standby", "shown"),
    [
        ("db-g1-small", False, "Trial (db-g1-small)"),
        ("db-custom-2-8192", True, "Team + HA (db-custom-2-8192)"),
        ("db-custom-8-32768", True, "db-custom-8-32768 + HA"),
    ],
)
def test_the_summary_is_grouped_and_has_no_price(
    cloud: Cloud, capsys, tier: str, standby: bool, shown: str
) -> None:
    cloud.run([*FIRST_RUN, "n"])
    capsys.readouterr()
    size = {"database_tier": tier, "database_high_availability": standby}
    cloud.script.print_summary({**cloud.settings, **size})
    output = capsys.readouterr().out
    positions = [
        output.index(name) for name in ("Google Cloud", "Database", "Access", "Language model")
    ]
    assert positions == sorted(positions)
    assert shown in output
    assert "user:" not in output
    assert "USD" not in output


def test_the_plan_has_no_empty_table(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    output = capsys.readouterr().out
    assert "New: 1, changed: 0, deleted: 0" in output
    assert "PostgreSQL database" in output

    show, none = cloud.script.show_plan, cloud.script.Counter()
    show({"create": none, "update": [], "delete": [], "release": []})
    assert capsys.readouterr().out.strip() == "No infrastructure changes."
    show({"create": none, "update": ["module.web.service[0]"], "delete": [], "release": []})
    output = capsys.readouterr().out
    assert "New: 0, changed: 1, deleted: 0" in output
    assert "Changed: module.web.service[0]" in output


@pytest.mark.parametrize("database_updated", [True, False])
@pytest.mark.parametrize("other_computer", [True, False])
def test_nothing_to_do_is_not_asked(
    cloud: Cloud, capsys, database_updated: bool, other_computer: bool
) -> None:
    cloud.run([*FIRST_RUN, "n"])
    image = cloud.script.image_name(
        "api", cloud.script.source_tag("api"), "my-project", "europe-west1"
    )
    result = "SUCCEEDED" if database_updated else "FAILED"
    rules = [
        ("completionStatus", 0, f"migrate\tEXECUTION_{result}"),
        ("run jobs list", 0, f"migrate\t{image}"),
        *running(cloud.tfvars.read_text(), services(cloud)),
        ("terraform show", 0, json.dumps({"resource_changes": []})),
        ("images describe", 0, ""),
    ]
    if other_computer:
        cloud.tfvars.unlink()
    capsys.readouterr()
    if other_computer:
        typed = ["1", *[""] * 10]
    else:
        # Change the size, or continue after the failed update.
        typed = ["2", *OTHER_SIZE] if database_updated else ["", ""]
    # Only a failed database update still needs a yes.
    assert cloud.run([*typed, *([] if database_updated else ["y"])], *rules) == 0
    output = capsys.readouterr().out
    assert "No infrastructure changes." in output
    assert ("Tride is up to date." in output) is database_updated
    assert ("nothing had to be copied" in output) is database_updated
    assert cloud.called("terraform apply") is not database_updated
    assert cloud.called("jobs execute migrate") is not database_updated
    assert cloud.called("dev/version.json")


GOOD = {
    "status.conditions[0].type": "\n".join(
        f"{name}\tReady\tTrue" for name in ("agents", "api", "parse", "web", "worker")
    ),
    "sql instances describe": "RUNNABLE\tALWAYS",
    "jobs list --format=value(metadata.name) ": "migrate\ncheck-model",
    "completionStatus": "migrate\tEXECUTION_SUCCEEDED",
    "ssl-certificates list": "ACTIVE\ttride-1-2-3-4.nip.io",
    "nip.io/mcp": "401 ",
    "curl": "302 https://accounts.google.com/o/oauth2",
}


def working(**changed: str) -> list[tuple[str, int, str]]:
    return [(part, 0, output) for part, output in {**GOOD, **changed}.items()]


@pytest.fixture
def web(cloud: Cloud) -> Cloud:
    """The cloud with a fake `curl` too."""
    shutil.copy(cloud.home / "bin/gcloud", cloud.home / "bin/curl")
    return cloud


@pytest.mark.parametrize(
    ("part", "output", "name", "expected", "text"),
    [
        ("curl", GOOD["curl"], "Web address", True, "asks for the Google sign-in"),
        ("jobs list --format=value(metadata.name) ", "migrate", "Model", None, "next update"),
        ("curl", "200 ", "Web address", False, "opens without the Google sign-in"),
        ("curl", "000 ", "Web address", False, "does not answer"),
        ("curl", "302 https://example.com/", "Web address", False, "unexpected answer 302"),
        ("nip.io/mcp", "200 ", "Agent address", False, "without a login"),
        ("nip.io/mcp", "503 ", "Agent address", False, "unexpected answer 503"),
        ("sql instances describe", "RUNNABLE\tNEVER", "Database", False, "make gcp"),
        ("sql instances describe", "FAILED\tALWAYS", "Database", False, "FAILED"),
        ("completionStatus", "migrate\tEXECUTION_FAILED", "Database", False, "last update"),
        ("status.conditions[0].type", "api\tReady\tFalse", "Services", False, "not ready: api"),
        ("ssl-certificates list", "ACTIVE\tother.example.com", "Certificate", False, "missing"),
        (
            "ssl-certificates list",
            "PROVISIONING\ttride-1-2-3-4.nip.io",
            "Certificate",
            None,
            "hour",
        ),
    ],
)
def test_the_check_finds_what_is_wrong(
    web: Cloud, part: str, output: str, name: str, expected: bool | None, text: str
) -> None:
    web.run([*FIRST_RUN, "n"])
    rules = [*working(**{part: output}), *web.rules]
    (web.home / "rules.json").write_text(json.dumps(rules))
    results = {result[0]: result[1:] for result in web.script.health("my-project")}
    assert results[name][0] is expected
    assert text in results[name][1]
    assert all(ok for other, (ok, _) in results.items() if other != name)


def test_addresses_wait_for_a_new_certificate(web: Cloud) -> None:
    web.run([*FIRST_RUN, "n"])
    waiting = {
        "ssl-certificates list": "PROVISIONING\ttride-1-2-3-4.nip.io",
        "nip.io/mcp": "000 ",
        "curl": "000 ",
    }
    (web.home / "rules.json").write_text(json.dumps([*working(**waiting), *web.rules]))
    results = web.script.health("my-project")
    assert [ok for _, ok, _ in results] == [True, True, None, None, None, True]


def test_diagnostics_test_the_installed_version_and_change_nothing(web: Cloud, capsys) -> None:
    web.run([*FIRST_RUN, "n"])
    installed = {"commit": "a" * 40, "name": "0.1.0"}
    rules = [
        ("version.json", 0, json.dumps(installed)),
        *working(),
        # The folder has other code and other settings than the running Tride.
        *running(web.tfvars.read_text(), services(web, old="web")),
    ]
    capsys.readouterr()
    assert web.run(["2"], *rules) == 0
    output = capsys.readouterr().out
    assert "Checking Tride 0.1.0" in output
    assert "All checks passed." in output
    for changing in ("terraform plan", "terraform apply", "storage cp", "builds submit"):
        assert not web.called(changing)


def test_only_the_selected_settings_are_asked(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    capsys.readouterr()
    typed = ["2", "1", f"{CLEAR}domain:example.com", "", "7", "", "n"]
    cloud.run(typed, *running(cloud.tfvars.read_text(), services(cloud)))
    output = capsys.readouterr().out
    assert "People and admin ─" in output
    assert "of 7" not in output
    assert "Model ─" not in output
    assert cloud.settings["iap_allowed_members"] == ["domain:example.com"]
    assert cloud.settings["iap_oauth_client_secret_version"] == "1"


def running_setup(cloud: Cloud) -> list[tuple[str, int, str]]:
    cloud.run([*FIRST_RUN, "n"])
    return running(cloud.tfvars.read_text(), services(cloud))


def test_several_settings_are_changed_in_one_go(cloud: Cloud, capsys) -> None:
    rules = running_setup(cloud)
    capsys.readouterr()
    people = ["1", f"{CLEAR}domain:example.com", ""]
    assert not cloud.settings.get("database_high_availability")
    cloud.run(["2", *people, *OTHER_SIZE, "n"], *rules)
    assert cloud.settings["iap_allowed_members"] == ["domain:example.com"]
    assert cloud.settings["database_high_availability"] is True
    assert len([call for call in cloud.calls if "terraform plan" in call]) == 1


def test_escape_in_a_question_keeps_only_that_setting(cloud: Cloud) -> None:
    rules = running_setup(cloud)
    before = cloud.settings
    # The people are typed, and Esc at the admin email drops both.
    people = ["1", f"{CLEAR}domain:example.com", ESC]
    cloud.run(["2", *people, *OTHER_SIZE, "n"], *rules)
    assert cloud.settings["iap_allowed_members"] == before["iap_allowed_members"]
    assert cloud.settings["database_high_availability"] is True


@pytest.mark.parametrize("back", ["8", ESC])
def test_going_back_with_changes_asks_first(cloud: Cloud, back: str) -> None:
    rules = [("activationPolicy)", 0, "ALWAYS"), *running_setup(cloud)]
    rules.insert(0, ("run jobs list", 0, "migrate\tEXECUTION_SUCCEEDED"))
    before = cloud.tfvars.read_text()
    size = ["5", DOWN]
    # Keep the changes, look at them, do not save, then discard them.
    typed = ["2", *size, back, "n", "7", "n", back, "y", "3", "n"]
    assert cloud.run(typed, *rules) == 0
    assert cloud.tfvars.read_text() == before
    assert not cloud.called("terraform plan")
    assert not (cloud.env_dir / ".setup_gcp_cache.json").exists()


def test_apply_without_changes_stays_in_the_menu(cloud: Cloud, capsys) -> None:
    rules = [("activationPolicy)", 0, "ALWAYS"), *running_setup(cloud)]
    rules.insert(0, ("run jobs list", 0, "migrate\tEXECUTION_SUCCEEDED"))
    assert cloud.run(["2", "7", ESC, "3", "n"], *rules) == 0
    assert "No settings changed yet." in capsys.readouterr().out
    assert not cloud.called("terraform plan")


def test_alert_email(cloud: Cloud) -> None:
    rules = running_setup(cloud)
    cloud.run(["2", "4", "alerts@example.com", "7", "", "n"], *rules)
    assert cloud.settings["alert_email"] == "alerts@example.com"
    # Empty is the admin again.
    rules = running(cloud.tfvars.read_text(), services(cloud))
    cloud.run(["2", "4", CLEAR, "7", "", "n"], *rules)
    assert cloud.settings["alert_email"] == ""


@pytest.mark.parametrize("newer", [True, False])
def test_the_settings_say_if_they_also_install_code(cloud: Cloud, capsys, newer: bool) -> None:
    cloud.run([*FIRST_RUN, "n"])
    images = services(cloud)
    if newer:
        images = images.replace(cloud.script.source_tag("api"), "older")
    rules = [
        ("activationPolicy)", 0, "ALWAYS"),
        ("run jobs list", 0, "migrate\tEXECUTION_SUCCEEDED"),
        *running(cloud.tfvars.read_text(), images),
    ]
    capsys.readouterr()
    settings = "3" if newer else "2"
    pause = "4" if newer else "3"
    assert cloud.run([settings, ESC, pause, "n"], *rules) == 0
    assert ("other code than the running Tride" in capsys.readouterr().out) is newer


def test_a_replaced_secret_is_never_shown_in_the_menu(cloud: Cloud, capsys) -> None:
    rules = running_setup(cloud)
    capsys.readouterr()
    cloud.run(["2", "2", "", "brand-new-secret", "7", "", "n"], *rules)
    assert cloud.stored["iap-oauth-client-secret"] == "brand-new-secret"
    assert "brand-new-secret" not in capsys.readouterr().out


def backup(number: int, **other: str) -> dict:
    return {
        "id": str(number),
        "type": "ON_DEMAND",
        "status": "SUCCESSFUL",
        "description": "Before the Tride update to abc1234",
        "windowStartTime": f"2026-12-{number:02}T10:00:00Z",
        **other,
    }


def update_rules(cloud: Cloud, *, old_code: bool = True) -> list[tuple[str, int, str]]:
    api = "old" if old_code else cloud.script.source_tag("api")
    image = cloud.script.image_name("api", api, "my-project", "europe-west1")
    change = {**SERVICE, "change": {"actions": ["update"]}}
    return [
        ("terraform show", 0, json.dumps({"resource_changes": [change]})),
        ("completionStatus", 0, "migrate\tEXECUTION_SUCCEEDED"),
        ("run jobs list", 0, f"migrate\t{image}"),
        *running(cloud.tfvars.read_text(), services(cloud, old="web")),
        ("images describe", 0, ""),
    ]


def test_an_update_saves_the_database_first_and_keeps_three_backups(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    backups = [
        *(backup(number) for number in (5, 9, 7, 8, 6)),
        backup(1, type="AUTOMATED"),
        backup(2, description="My own backup"),
        backup(3, status="RUNNING"),
    ]
    listed = ("sql backups list", 0, json.dumps(backups))
    started = ("sql backups create", 0, "operation-1")
    assert cloud.run(["", "", "y"], started, listed, *update_rules(cloud)) == 0
    created = next(i for i, call in enumerate(cloud.calls) if "sql backups create" in call)
    migrated = max(i for i, call in enumerate(cloud.calls) if "jobs execute migrate" in call)
    applied = max(i for i, call in enumerate(cloud.calls) if "terraform apply" in call)
    waited = next(i for i, call in enumerate(cloud.calls) if "wait operation-1" in call)
    assert applied < created < waited < migrated
    assert "--location=europe-west1" in cloud.calls[created]
    deleted = [call.split()[4] for call in cloud.calls if "sql backups delete" in call]
    assert sorted(deleted) == ["5", "6"]


@pytest.mark.parametrize("command", ["sql backups create", "sql operations wait"])
def test_without_a_backup_the_database_is_not_updated(cloud: Cloud, capsys, command: str) -> None:
    cloud.run([*FIRST_RUN, "n"])
    failed = (command, 1, "PERMISSION_DENIED")
    assert cloud.run(["", "", "y"], failed, *update_rules(cloud)) == 1
    assert not cloud.called("jobs execute migrate")
    assert not cloud.called("run services update")
    assert not cloud.called("sql backups delete")
    assert "PERMISSION_DENIED" in capsys.readouterr().out


def test_no_backup_without_a_database_update(cloud: Cloud) -> None:
    assert cloud.run([*FIRST_RUN, "y"]) == 0
    assert not cloud.called("sql backups create")
    assert cloud.run(["", "", "y"], *update_rules(cloud, old_code=False)) == 0
    assert not cloud.called("sql backups create")


def test_an_update_does_not_fail_because_of_old_backups(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    failed = ("sql backups list", 1, "PERMISSION_DENIED")
    assert cloud.run(["", "", "y"], failed, *update_rules(cloud)) == 0
    assert "Old backups could not be removed" in capsys.readouterr().out


@pytest.mark.parametrize("token", ['{"token": "abc"}', "[]", "no json", "{}"])
def test_a_published_image_is_copied_and_another_is_built(web: Cloud, capsys, token: str) -> None:
    web.run([*FIRST_RUN, "n"])
    tag = web.script.source_tag("web")
    rules = [
        ("ghcr.io/token", 0, token),
        (f"tride/web/manifests/{tag}", 0, "HTTP/2 200"),
        ("ghcr.io/v2", 22, ""),
        ("images describe", 1, ""),
        *working(),
        *update_rules(web),
    ]
    assert web.run(["", "", "y"], *rules) == 0
    copied = [call for call in web.calls if "--no-source" in call]
    output = capsys.readouterr().out
    assert ("copied from GitHub" in output) is bool(copied)
    assert "built from this folder, 5 to 10 minutes" in output
    built = [call for call in web.calls if "builds submit" in call and call not in copied]
    assert len(copied) == (1 if "abc" in token else 0)
    assert len(built) == 3 - len(copied)
    if copied:
        target = "europe-west1-docker.pkg.dev/my-project/tride/web"
        assert f"_SOURCE=ghcr.io/serhiinkh/tride/web:{tag},_TARGET={target}:{tag}" in copied[0]
        applied = max(i for i, call in enumerate(web.calls) if "terraform apply" in call)
        assert web.calls.index(copied[0]) < applied


@pytest.mark.parametrize("policy", ["ALWAYS", "NEVER"])
def test_an_update_starts_a_paused_database_first(cloud: Cloud, capsys, policy: str) -> None:
    cloud.run([*FIRST_RUN, "n"])
    # A paused database puts "Resume database" first in the menu.
    menu = DOWN if policy == "NEVER" else ""
    rules = [("value(settings.activationPolicy)", 0, policy), *update_rules(cloud)]
    capsys.readouterr()
    assert cloud.run([menu, "", "y"], *rules) == 0
    started = [i for i, call in enumerate(cloud.calls) if "activation-policy=ALWAYS" in call]
    assert len(started) == (1 if policy == "NEVER" else 0)
    assert ("Start the paused database" in capsys.readouterr().out) is bool(started)
    if started:
        applied = [i for i, call in enumerate(cloud.calls) if "terraform apply" in call]
        assert applied[0] < started[0] < applied[-1]


def test_an_update_stops_if_the_database_does_not_start(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    failed = ("activation-policy=ALWAYS", 1, "PERMISSION_DENIED")
    paused = ("value(settings.activationPolicy)", 0, "NEVER")
    assert cloud.run([DOWN, "", "y"], failed, paused, *update_rules(cloud)) == 1
    assert not cloud.called("sql backups create")
    assert not cloud.called("jobs execute migrate")


def test_escape_goes_back_to_the_menu(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    before = cloud.tfvars.read_text()
    rules = [
        ("value(settings.activationPolicy)", 0, "ALWAYS"),
        ("run jobs list", 0, "migrate\tEXECUTION_SUCCEEDED"),
        *running(before, services(cloud)),
    ]
    checks = len([call for call in cloud.calls if "run services list" in call])
    # Change settings, back with Esc, then pause the database, and no.
    typed = ["2", ESC, "3", "n"]
    assert cloud.run(typed, *rules) == 0
    assert cloud.tfvars.read_text() == before
    assert not cloud.called("terraform init")
    # Going back does not check everything again.
    assert len([call for call in cloud.calls if "run services list" in call]) == checks + 1


def test_the_check_finds_a_model_without_an_answer(web: Cloud) -> None:
    web.run([*FIRST_RUN, "n"])
    rules = [("jobs execute check-model", 1, ""), *working(), *web.rules]
    (web.home / "rules.json").write_text(json.dumps(rules))
    assert web.script.health("my-project")[-1][:2] == ("Model", False)


def test_the_check_does_not_start_a_private_model(web: Cloud) -> None:
    web.run([*FIRST_RUN, "n"])
    with web.tfvars.open("a") as file:
        file.write("use_private_inference = true\n")
    (web.home / "rules.json").write_text(json.dumps([*working(), *web.rules]))
    assert "Model" not in [name for name, _, _ in web.script.health("my-project")]
    assert not web.called("jobs execute check-model")


@pytest.mark.parametrize("policy", ["ALWAYS", "NEVER", ""])
def test_the_menu_offers_to_stop_or_start_the_database(web: Cloud, capsys, policy: str) -> None:
    web.run([*FIRST_RUN, "n"])
    database = ("activationPolicy", 0 if policy else 1, policy)
    rules = [database, *working(), *running(web.tfvars.read_text(), services(web)), *web.rules]
    (web.home / "rules.json").write_text(json.dumps(rules))
    options: list[str] = []
    web.monkeypatch.setattr(
        web.script, "choose", lambda label, shown, default: options.extend(shown) or 0
    )
    capsys.readouterr()

    choice, _ = web.script.ask_what_now(web.settings)

    stop, start = "Pause database", "Resume database"
    assert (stop in options, start in options) == (policy == "ALWAYS", policy == "NEVER")
    if stop in options:
        assert options.index(stop) == options.index("Change settings") + 1
    assert choice == ("start" if policy == "NEVER" else "check")
    assert ("The database is paused" in capsys.readouterr().out) is (policy == "NEVER")


@pytest.mark.parametrize("answer", ["y", "n"])
def test_the_database_is_stopped_only_after_a_yes(web: Cloud, capsys, answer: str) -> None:
    web.run([*FIRST_RUN, "n"])
    rules = [
        ("value(settings.activationPolicy)", 0, "ALWAYS"),
        *working(),
        *running(web.tfvars.read_text(), services(web)),
    ]
    assert web.run(["3", answer], *rules) == 0
    assert web.called("patch tride-pg --activation-policy=NEVER") is (answer == "y")
    assert not web.called("terraform init")
    assert not web.called("terraform apply")


def test_starting_the_database_also_checks_tride(web: Cloud, capsys) -> None:
    web.run([*FIRST_RUN, "n"])
    rules = [
        ("value(settings.activationPolicy)", 0, "NEVER"),
        *working(),
        *running(web.tfvars.read_text(), services(web)),
    ]
    capsys.readouterr()
    assert web.run(["1"], *rules) == 0
    assert web.called("patch tride-pg --activation-policy=ALWAYS")
    assert not web.called("terraform apply")
    assert "All checks passed." in capsys.readouterr().out


def test_a_failed_stop_is_reported(web: Cloud) -> None:
    web.run([*FIRST_RUN, "n"])
    rules = [
        ("instances patch", 1, "PERMISSION_DENIED"),
        ("value(settings.activationPolicy)", 0, "ALWAYS"),
        *working(),
        *running(web.tfvars.read_text(), services(web)),
    ]
    assert web.run(["3", "y"], *rules) == 1


# --- Secrets ---

SAVED = ("secrets versions list", 0, "1\tenabled")


def test_secrets_of_an_older_version_move_out_of_the_settings(cloud: Cloud, capsys) -> None:
    cloud.run([*FIRST_RUN, "n"])
    cloud.tfvars.write_text(RUNNING)
    listed = ("secrets versions list connector-token-secret", 0, "4\tenabled")
    value = ("secrets versions access 4 --secret=connector-token-secret", 0, "keep-me")

    assert cloud.run(["", "", "n"], listed, value) == 1

    text = cloud.tfvars.read_text()
    for secret in ('"old"', "drive-secret", "keep-me"):
        assert secret not in text
    assert cloud.settings["iap_oauth_client_secret_version"] == "1"
    assert cloud.settings["google_drive_client_secret_version"] == "1"
    assert cloud.stored["iap-oauth-client-secret"] == "old"
    assert cloud.stored["google-drive-client-secret"] == "drive-secret"
    assert "connector-token-secret" not in cloud.stored
    output = capsys.readouterr().out
    assert "safer to replace them" in output
    assert "drive-secret" not in output


@pytest.mark.parametrize("value", ["", "keep-me"])
def test_the_key_of_connected_accounts_is_never_replaced(cloud: Cloud, value) -> None:
    """Another one would lock everybody out of the accounts they connected."""
    cloud.run([*FIRST_RUN, "n"])
    if value:
        with cloud.tfvars.open("a") as file:
            file.write(f'connector_token_secret = "{value}"\n')
    same = ("secrets versions access 1 --secret=connector-token-secret", 0, "keep-me")

    cloud.run(["", "", "n"], same, SAVED)

    assert not cloud.stored
    assert not cloud.called("secrets create")


@pytest.mark.parametrize(
    "answer",
    [
        ("secrets versions list", 1, "ERROR: PERMISSION_DENIED: Permission denied."),
        ("secrets versions list", 1, "ERROR: the network is unreachable"),
        ("secrets versions list", 0, "1\tdisabled"),
    ],
)
def test_an_unclear_answer_never_creates_a_new_secret(cloud: Cloud, answer) -> None:
    cloud.run([*FIRST_RUN, "n"])
    with pytest.raises(SystemExit):
        cloud.run([""], answer)
    assert not cloud.stored
    assert not cloud.called("secrets create")
    assert not cloud.called("terraform plan")


def test_a_stopped_setup_leaves_no_secret_on_the_computer(cloud: Cloud) -> None:
    # It stops at the question about people, after the secret was typed.
    with pytest.raises(AssertionError, match="more questions"):
        cloud.run(FIRST_RUN[:6])
    cache = (cloud.env_dir / ".setup_gcp_cache.json").read_text()
    assert CLIENT_ID in cache
    assert "cret$" not in cache


def test_the_provider_key_goes_only_to_secret_manager(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN[:8], "2", "", "", "my-api-key", "", "n"])
    assert cloud.stored["openai-api-key"] == "my-api-key"
    assert cloud.settings["openai_api_key_version"] == "1"
    assert "my-api-key" not in cloud.tfvars.read_text()
    assert cloud.settings["base_model"] == "gpt-6-luna"
    assert cloud.settings["embedding_model"] == "text-embedding-3-small"


def test_another_search_model_for_a_running_setup(cloud: Cloud, capsys) -> None:
    # Enter for everything before the models.
    typed = ["1", *[""] * 9, "", "2", "", "my-api-key", "", "n"]
    cloud.run(typed, *running(RUNNING))
    assert cloud.settings["embedding_model"] == "text-embedding-3-small"
    output = " ".join(capsys.readouterr().out.split())
    assert "Search keeps gemini-embedding-001 until you prepare your documents" in output


def test_models_of_different_providers(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN[:8], "", "", "2", "my-api-key", "", "n"])
    # Our defaults are not written down, so a later version can change them.
    assert cloud.settings["decision_model"] == "gpt-6-luna"
    assert "base_model" not in cloud.settings and "embedding_model" not in cloud.settings


def test_the_menu_has_only_models_from_the_list_of_tride() -> None:
    for name, models in _models().items():
        role = name.removesuffix("_model")
        for model, providers in models.items():
            for provider in providers:
                settings = Settings(_env_file=None, **{name: f"{provider}/{model}"})
                assert choose_model(settings, role).tested


def test_old_model_settings_never_turn_into_gemini(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    before = cloud.tfvars.read_text()
    cloud.tfvars.write_text(before.replace("decision_model", "cloud_decision_model"))
    with cloud.tfvars.open("a") as file:
        file.write('cloud_decision_model = "off"\n')
    cloud.run(["", "", "n"])
    assert cloud.settings["decision_model"] == "off"
    with cloud.tfvars.open("a") as file:
        file.write('cloud_model_provider = "openai_compat"\n')
    text = cloud.tfvars.read_text()
    cloud.tfvars.write_text("\n".join(x for x in text.splitlines() if "base_model" not in x) + "\n")
    with pytest.raises(SystemExit, match="new names since 0.6.0"):
        cloud.run([""])


def test_terraform_letting_go_of_the_secrets_is_applied(cloud: Cloud, capsys) -> None:
    """Without this, the old state would keep the values when nothing else changed."""
    cloud.run([*FIRST_RUN, "n"])
    forgotten = {
        "mode": "managed",
        "type": "google_secret_manager_secret_version",
        "address": "module.secret_jwt.google_secret_manager_secret_version.this",
        "change": {"actions": ["forget"]},
    }
    plan = ("terraform show", 0, json.dumps({"resource_changes": [forgotten]}))
    assert cloud.run(["", "", "y"], plan) == 0
    assert "They stay in Secret Manager" in capsys.readouterr().out
    assert cloud.called("terraform apply")


def test_deleting_a_secret_is_never_possible(cloud: Cloud) -> None:
    deleted = {
        "mode": "managed",
        "type": "google_secret_manager_secret",
        "address": "module.secret_jwt.google_secret_manager_secret.this",
        "change": {"actions": ["delete"]},
    }
    plan = ("terraform show", 0, json.dumps({"resource_changes": [deleted]}))
    assert cloud.run(FIRST_RUN, plan) == 1
    assert not cloud.called("terraform apply")


def test_only_old_copies_of_the_settings_are_removed_and_only_once(cloud: Cloud) -> None:
    file = "gs://my-project-terraform-state/dev/"
    copies = [
        (
            "--all-versions " + file + "default.tfstate",
            0,
            f"{file}default.tfstate#9\n{file}default.tfstate#10\n{file}default.tfstate#8",
        ),
        ("--all-versions " + file + "settings.tfvars", 0, f"{file}settings.tfvars#3"),
    ]
    assert cloud.run([*FIRST_RUN, "y"], *copies) == 0
    [removed] = [call for call in cloud.calls if "storage rm" in call]
    assert removed == f"gcloud storage rm {file}default.tfstate#8 {file}default.tfstate#9"
    assert cloud.called("--update-labels=tride-secrets=removed")

    done = ("buckets describe", 0, json.dumps({"labels": {"tride-secrets": "removed"}}))
    assert cloud.run(["", "", "y"], done, *copies) == 0
    assert not cloud.called("storage rm")


def test_old_copies_stay_when_the_update_fails(cloud: Cloud) -> None:
    assert cloud.run([*FIRST_RUN, "y"], ("terraform apply", 1, "failed")) == 1
    assert not cloud.called("storage rm")
    assert not cloud.called("--all-versions")


def test_the_role_viewer_cannot_read_the_state(cloud: Cloud) -> None:
    role = "roles/storage.legacyObjectReader"
    policy = {"bindings": [{"role": role, "members": ["projectViewer:my-project"]}]}
    cloud.run([*FIRST_RUN, "n"], ("get-iam-policy", 0, json.dumps(policy)))
    assert cloud.called(
        "remove-iam-policy-binding gs://my-project-terraform-state "
        f"--member=projectViewer:my-project --role={role}"
    )


def test_an_old_terraform_is_refused(cloud: Cloud) -> None:
    with pytest.raises(SystemExit, match="1.11 or newer"):
        cloud.run([], ("terraform version", 0, "Terraform v1.10.5"))


def test_a_server_of_your_own_with_two_addresses(cloud: Cloud) -> None:
    cloud.run([*FIRST_RUN, "n"])
    with cloud.tfvars.open("a") as file:
        file.write('custom_embedding_base_url = "https://vectors.example.com/v1"\n')
    models = ["3", "my-model", "3", "my-vectors", ""]
    cloud.run(["2", "3", *models, "models.example.com/v1", "one", "two", "8", "", "n"])
    assert cloud.stored["custom-api-key"] == "one"
    assert cloud.stored["custom-embedding-api-key"] == "two"
    assert cloud.settings["base_model"] == "custom/my-model"
    assert cloud.settings["embedding_model"] == "custom/my-vectors"
    # Without a choice, no text goes to another provider.
    assert not cloud.settings.get("decision_model")
    assert cloud.settings["custom_base_url"] == "https://models.example.com/v1"
