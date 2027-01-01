"""Guided Google Cloud setup: asks, writes the Terraform settings, shows the plan, applies it.

Run it again at any time. It starts from the settings of the running setup, shows every
change before it is saved, and never deletes the database, the files or the generated keys.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
from collections import Counter, deque
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from typing import Any

import questionary
from prompt_toolkit.key_binding import KeyBindings, merge_key_bindings
from rich.box import SIMPLE_HEAD, SIMPLE_HEAVY
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.table import Table

ROOT = Path(__file__).resolve().parents[1]
ENV_DIR = ROOT / "infra" / "terraform" / "environments" / "dev"
BACKEND_FILE = ENV_DIR / "backend.hcl"
TFVARS_FILE = ENV_DIR / "terraform.tfvars"
PLAN_FILE = ENV_DIR / "setup.tfplan"
LOG_FILE = ENV_DIR / "setup.log"
# Answers of an unfinished run, without secrets. Gitignored, owner only.
CACHE_FILE = ENV_DIR / ".setup_gcp_cache.json"

REPOSITORY = "https://github.com/serhiinkh/tride"
PUBLISHED_IMAGES = "serhiinkh/tride"  # On ghcr.io. The Release workflow writes them.
VERSION_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?")

BILLING_LIMIT_URL = "https://support.google.com/code/contact/billing_quota_increase"

REGIONS = [
    ("europe-west1", "EU, Belgium"),
    ("europe-west4", "EU, Netherlands"),
    ("europe-west3", "EU, Germany"),
    ("us-central1", "US, Iowa"),
]

# Estimated USD a month without use: US list prices, 730 hours, model use excluded.
DISK_PRICE = 3
ENTRY_PRICE = 25  # Load balancer and request limits.

SIZES = [
    {
        "name": "Trial",
        "settings": {"database_tier": "db-g1-small", "database_high_availability": False},
        "database_price": 26,
        "best_for": "A short trial",
        "processor": "Shared",
        "memory": "1.7 GB",
        "outage": "Waits for repair",
        "promise": "No",
    },
    {
        "name": "Team",
        "settings": {"database_tier": "db-custom-2-8192", "database_high_availability": False},
        "database_price": 101,
        "best_for": "Daily team work",
        "processor": "2 cores",
        "memory": "8 GB",
        "outage": "Waits for repair",
        "promise": "No",
    },
    {
        "name": "Team + HA",
        "settings": {"database_tier": "db-custom-2-8192", "database_high_availability": True},
        "database_price": 202,
        "disk_price": 7,
        "best_for": "Fast recovery",
        "processor": "2 cores, twice",
        "memory": "8 GB, twice",
        "outage": "Back in 1 minute",
        "promise": "Yes",
    },
]

RECOMMENDED_SIZE = "Team"

# The tested models that do not run on a server of your own. Tride has the full list in
# engine/model_choice.py, and a test compares them. The first one is our default.
MODELS = {
    "base_model": {"gemini-4-hydrogen": "Gemini", "gpt-6-luna": "OpenAI"},
    "embedding_model": {"gemini-embedding-001": "Gemini", "text-embedding-3-small": "OpenAI"},
    "decision_model": {"gemini-decision-2": "Gemini", "gpt-6-luna": "OpenAI"},
}

# What each image contains, from its Dockerfile. A change here means a new version.
IMAGE_SOURCES = {
    "api": (
        "pyproject.toml",
        "uv.lock",
        "python-packages/engine",
        "apps/worker",
        "apps/api",
    ),
    "web": (
        "pnpm-workspace.yaml",
        "pnpm-lock.yaml",
        "package.json",
        "turbo.json",
        "packages",
        "apps/web",
    ),
    "parse": ("python-packages/engine/src", "scripts/warm_parse_models.py", "apps/parse"),
}
NOT_SOURCE = {"node_modules", "dist", "tests", "__pycache__", ".turbo", ".DS_Store"}
BUILD_MINUTES = {"api": "5 to 10", "web": "2 to 5", "parse": "10 to 15"}
SERVICE_IMAGES = {"api": "api", "agents": "api", "worker": "api", "parse": "parse", "web": "web"}

# Replaced when a domain changes. The new one is created first and no data is lost.
REPLACEABLE_TYPES = {"google_compute_managed_ssl_certificate"}
# Only the permission to read a secret that no service uses any more. The secret stays.
HARMLESS_DELETES = {"google_secret_manager_secret_iam_member"}
# Losing one of these loses data or the access to it, so this script never deletes them.
KEPT_TYPES = {
    "google_sql_database_instance",
    "google_sql_database",
    "google_storage_bucket",
    "google_secret_manager_secret",
    "google_secret_manager_secret_version",
    "random_password",
}

# Secret Manager holds the values. The settings only name the version, for example
# `iap_oauth_client_secret_version = "2"`. Each entry is the setting and the name of the secret.
ENTERED_SECRETS = {
    "iap_oauth_client_secret": "iap-oauth-client-secret",
    "google_drive_client_secret": "google-drive-client-secret",
    "openai_api_key": "openai-api-key",
    "custom_api_key": "custom-api-key",
    "custom_embedding_api_key": "custom-embedding-api-key",
}
# Made here once. Another connector secret would lock everybody out of their connected accounts.
GENERATED_SECRETS = {
    "jwt_secret": "jwt-secret",
    "connector_token_secret": "connector-token-secret",
}
SECRET_SETTINGS = {*ENTERED_SECRETS, *GENERATED_SECRETS}

# Google keeps a backup like this until somebody deletes it, so the setup removes its old ones.
BACKUP_NAME = "Before the Tride update"
KEPT_BACKUPS = 3

REQUIRED = (
    "project_id",
    "region",
    "iap_oauth_client_id",
    "iap_allowed_members",
)


def main(version: str = "", *, again: bool = False) -> int:
    """With a version, a setup that exists goes directly to the plan of that version.

    `again` is for somebody who went back to the first menu.
    """
    if not again:
        show_welcome()
    if version:
        use_version(version.removeprefix("v"))

    if not again:
        with console.status("Checking the tools and your login"):
            missing = missing_logins()
        log_in(missing)

    saved, unfinished = load_saved(), load_unfinished()
    choice, installed = "ask", False
    if is_complete(saved):
        choice, installed = install_directly(saved, version) if version else ("", False)
        if not choice:
            choice, installed = ask_what_now(saved)
        if choice.startswith("v"):
            # This starts again from that version, unless the folder already has it.
            version = choice.removeprefix("v")
            use_version(version)
            choice = "continue"
        if choice in ("stop", "start"):
            return switch_database(str(saved["project_id"]), start=choice == "start")
        if choice == "check":
            write_private(LOG_FILE, "")
            return run_health(str(saved["project_id"]))
    elif unfinished.get("project_id"):
        note("\nThe last setup was not finished. Your earlier answers are filled in.")
    if choice == "other":
        installed = False
        if unfinished.get("project_id") == saved["project_id"]:
            unfinished = {}
        saved = {}
    if choice in ("continue", "change"):
        project_id = str(saved["project_id"])
        ensure_project(project_id)
        if choice == "continue" or unfinished.get("project_id") != project_id:
            unfinished = {}
    else:
        title(1, "Project")
        project_id = ask_project(str(unfinished.get("project_id", "")))
        # Sign-in clients and people belong to one project.
        if unfinished.get("project_id") != project_id:
            unfinished = {}
    answers = {**saved, **unfinished, "project_id": project_id}

    running = find_running(project_id)
    before = saved
    if running is not None:
        answers, before = start_from_running(answers, saved, running)
        if choice in ("ask", "other"):
            installed = installation(project_id)[0] == "installed"
    if choice == "change":
        if not change_settings(answers, before, is_running=running is not None):
            CACHE_FILE.unlink(missing_ok=True)
            return main(again=True)
    else:
        if choice != "continue":
            ask_everything(answers, before, is_running=running is not None)
        if before and not confirm_changes(before, answers):
            CACHE_FILE.unlink(missing_ok=True)
            print("Stopped. Nothing was changed.")
            return 0

    ensure_bootstrap_apis(project_id)
    store_secrets(project_id, str(answers["region"]), answers)
    write_backend(project_id)
    write_tfvars(answers)
    CACHE_FILE.unlink(missing_ok=True)
    print_summary(answers)
    print(f"\nSaved in {TFVARS_FILE.relative_to(ROOT)}")
    if running is None:
        explain(
            "Next, Terraform makes a plan. This creates a small storage bucket for its records, "
            "which costs almost nothing. Then you see the full list and the Google Cloud cost, "
            "and decide if it is created."
        )
    else:
        explain(
            "Next, Terraform compares these settings with your project. Then you see what would "
            "change, and decide if it is applied."
        )
    # Choosing a version or changes already means yes. The plan still needs a yes of its own.
    if not version and choice != "change" and not yes_no("Show the plan?", default=True):
        print("Stopped. Run `make gcp` to continue.")
        return 0

    ensure_state_bucket(project_id, str(answers["region"]))
    previous = installed_version(project_id) if installed else None
    if not run_deploy(
        project_id,
        str(answers["region"]),
        answers,
        is_running=running is not None,
        # Without this, the setup stops when it finds nothing to change.
        installed=installed,
    ):
        print("\nNot finished. Run `make gcp` to continue. Finished steps are kept.")
        return 1
    remove_old_copies(project_id)
    show_health(project_id)
    if installed:
        show_installed(previous, folder_version())
    else:
        print_post_deploy(str(answers.get("bootstrap_admin_email", "")))
    return 0


def show_welcome() -> None:
    console.print(
        Panel(
            "Answer a few questions, check the plan, and Tride is set up for you.\n"
            "You see every change before you decide.\n"
            "\n"
            "[bold]Arrow keys[/]  move in a list      [bold]Space[/]   turns an option on or off\n"
            "[bold]Enter[/]       confirms            [bold]Ctrl+C[/]  stops and keeps your answers",
            title="Tride on Google Cloud",
            title_align="left",
            expand=False,
            padding=(1, 2),
        )
    )


# --- A setup that already runs ---


def install_directly(saved: dict, version: str) -> tuple[str, bool]:
    """Skips the menu for a chosen version. Empty if Google does not say what is installed."""
    project_id = str(saved["project_id"])
    with console.status("Checking previous installations"):
        state = installation(project_id)[0]
        installed = installed_version(project_id) if state == "installed" else None
        paused = state == "installed" and database_policy(project_id) == "NEVER"
    if state == "unknown":
        return "", False
    now = f" Installed now: {escape(short_name(installed))}." if installed else ""
    name = escape(version.removeprefix("v"))
    console.print(f"\nVersion [bold]{name}[/] for [bold]{project_id}[/] ({saved['region']}).{now}")
    if paused:
        warn("The database is paused. Installing changes also resumes it.")
    return "continue", state == "installed"


def ask_what_now(saved: dict) -> tuple[str, bool]:
    """What to do with the saved project, and if Tride is installed there."""
    project_id = str(saved["project_id"])
    with console.status("Checking previous installations"):
        state, outdated, since, installed, versions, policy = look_up(project_id)
        folder = folder_version()
        release = newest_release(versions, installed, folder)
        new_files = has_new_files(installed, folder)
    place = f"[bold]{project_id}[/] ({saved['region']})"
    options = {"change": "Change settings", "other": "Set up another project"}
    if state == "installed":
        console.print(f"\nTride is installed in {place}.\n")
        version = folder_name(folder)
        difference, is_older = compare_versions(installed, folder)
        to_update = ", ".join(outdated)
        if new_files and not outdated:
            to_update = "only the setup files, because the same images already run"
        elif not outdated and installed and folder and installed["commit"] != folder["commit"]:
            to_update = "nothing from this folder, the changes are not part of the running Tride"
        show_versions(installed, folder, since, difference, to_update)
        new = release.removeprefix("v")
        if not new and new_files and not is_older:
            # The folder already has the new version.
            new = str((folder or {}).get("name", ""))
        # Candidates are not announced.
        if new and "-" not in new:
            show_new_version(new, installed)
        options = {"check": "Run diagnostics", **options}
        if (outdated or new_files) and is_older:
            warn("Get the newest code first, for example with `git pull`.")
            older = {"continue": f"Go back to {version}"}
            other = {"other": options.pop("other")}
            options = {**options, **older, **other}
        elif outdated or new_files:
            options = {"continue": f"Update to {version}", **options}
        if release:
            # The value is the tag, which is not in the folder yet.
            options = {release: f"Update to version {release.removeprefix('v')}", **options}
        if versions:
            rest = {name: options.pop(name) for name in ("change", "other")}
            options = {**options, "versions": "Choose a version", **rest}
        if policy == "NEVER":
            warn("The database is paused, so Tride cannot be used. An update also resumes it.")
            options = {"start": "Resume database", **options}
        elif policy:
            other = {"other": options.pop("other")}
            options = {**options, "stop": "Pause database", **other}
    elif state == "unfinished":
        console.print(f"\nThe installation in {place} is not finished.")
        options = {"continue": "Continue installation", **options}
    else:
        console.print(f"\nSaved settings: {place}")
        warn("Could not check if Tride is installed there.")
        options = {"continue": "Continue with these settings", **options}
    while True:
        choice = list(options)[choose("What now?", list(options.values()), 0)]
        if choice == "versions":
            choice = ask_version(versions, installed, folder)
        if choice:
            return choice, state == "installed"


@cache
def look_up(project_id: str) -> tuple:
    """What the first menu needs from outside. Asked once, so going back to it is quick."""
    state, outdated, since = installation(project_id)
    if state != "installed":
        return state, outdated, since, None, {}, ""
    versions = published_versions() if folder_version() else {}
    policy = database_policy(project_id)
    return state, outdated, since, installed_version(project_id), versions, policy


def folder_version() -> dict | None:
    """The commit of this folder, or None without Git."""
    commit = capture(["git", "log", "-1", "--format=%H%x09%cs%x09%s"], cwd=ROOT)
    if not commit or commit.count("\t") < 2:
        return None
    changes = capture(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT)
    version = {
        **dict(zip(("commit", "date", "title"), commit.split("\t", 2), strict=True)),
        "local_changes": bool(changes),
    }
    tags = (capture(["git", "tag", "--points-at", "HEAD"], cwd=ROOT) or "").splitlines()
    names = [tag for tag in tags if VERSION_TAG.fullmatch(tag)]
    if names and not changes:
        # A release has the same commit as its last candidate.
        version["name"] = max(names, key=version_order).removeprefix("v")
    return version


def short_name(version: dict) -> str:
    return str(version.get("name") or version["commit"][:7])


def version_order(tag: str) -> tuple[float, ...]:
    """Sorts tags. A release comes after its candidates."""
    found = VERSION_TAG.fullmatch(tag)
    assert found is not None
    return tuple(float("inf") if part is None else int(part) for part in found.groups())


def folder_name(folder: dict | None) -> str:
    if folder and folder.get("name"):
        return f"version {folder['name']}"
    commit = f" ({folder['commit'][:7]})" if folder else ""
    return f"the code in this folder{commit}"


def published_versions() -> dict[str, str]:
    """The tag and commit of each published version, the newest first. Empty without internet."""
    # A slow connection must not block the menu.
    git = ["git", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=10"]
    listed = capture([*git, "ls-remote", "--tags", "--refs", REPOSITORY], cwd=ROOT) or ""
    tags = dict(reversed(line.split("\trefs/tags/", 1)) for line in listed.splitlines())
    names = sorted(filter(VERSION_TAG.fullmatch, tags), key=version_order, reverse=True)
    return {tag: tags[tag] for tag in names}


def newest_release(versions: dict[str, str], installed: dict | None, folder: dict | None) -> str:
    """The tag of the newest release, or empty if the setup already has it."""
    # A candidate is not offered by itself. People find it under "Choose a version".
    newest = next((tag for tag in versions if "-" not in tag), "")
    if not newest:
        return ""
    # The menu offers the version of the folder anyway.
    if folder and folder.get("name") == newest.removeprefix("v"):
        return ""
    # The folder can be newer than the release and still have an old setup.
    commit = installed["commit"] if installed else "HEAD"
    contained = ["git", "merge-base", "--is-ancestor", versions[newest], commit]
    return "" if capture(contained, cwd=ROOT) is not None else newest


SHOWN_VERSIONS = 8


def ask_version(versions: dict[str, str], installed: dict | None, folder: dict | None) -> str:
    """The tag of a published version, `continue` for this folder, or empty to go back."""
    # Each choice is a list of colors and texts.
    choices: dict[str, list[tuple[str, str]]] = {}
    in_folder = f"v{folder['name']}" if folder and folder.get("name") else ""
    if not in_folder:
        choices["continue"] = [("", f"T{folder_name(folder)[1:]}")]
    for tag in list(versions)[:SHOWN_VERSIONS]:
        choices[tag] = [("", tag.removeprefix("v"))]
        if "-" in tag:
            choices[tag].append(("fg:ansibrightblack", "  release candidate, for testing"))
        if installed and installed.get("name") == tag.removeprefix("v"):
            choices[tag].append(("fg:ansigreen", "  installed"))
        if tag == in_folder:
            choices[tag].append(("fg:ansicyan", "  in this folder"))
    if len(versions) > SHOWN_VERSIONS:
        note("For an older version, run for example `make gcp VERSION=0.1.0`.")
    print()
    question = questionary.select(
        "Which version? Esc goes back.",
        # With colors, the numbers are not added by themselves.
        choices=[
            questionary.Choice([("", f"{number}) "), *text], value=name)
            for number, (name, text) in enumerate(choices.items(), 1)
        ],
        use_shortcuts=True,
        instruction=GAP,
    )

    @question.application.key_bindings.add("escape", eager=True)
    def _(event) -> None:
        event.app.exit(result="")

    return question.unsafe_ask()


def use_version(version: str) -> None:
    """Switches this folder to a published version and starts its own setup.

    The setup and the Terraform files have to come from the same version as the images. Settings
    are not in Git, so they stay.
    """
    tag = f"v{version}"
    if not VERSION_TAG.fullmatch(tag):
        raise SystemExit(f"{version!r} is not a version. Use for example VERSION=0.1.0.")
    folder = folder_version()
    if folder is None:
        raise SystemExit("This folder does not use Git, so it cannot switch to a version.")
    fetch = ["git", "fetch", "--quiet", "--no-tags", REPOSITORY, f"refs/tags/{tag}:refs/tags/{tag}"]
    with console.status(f"Getting version {version}"):
        fetched = capture(fetch, cwd=ROOT) is not None
        commit = capture(["git", "rev-parse", "--verify", f"{tag}^{{commit}}"], cwd=ROOT)
    if commit is None or not fetched:
        raise SystemExit(f"Could not get version {version}. Check the number and your internet.")
    if commit == folder["commit"] and not folder["local_changes"]:
        return
    if folder["local_changes"]:
        raise SystemExit(
            "Files of Tride are changed in this folder. Commit or undo the changes first."
        )
    branch = capture(["git", "branch", "--show-current"], cwd=ROOT)
    back = f" Go back to your branch later with `git switch {branch}`." if branch else ""
    explain(f"This folder switches to version {version}. Your settings stay.{back}")
    if not yes_no("Switch this folder?", default=True):
        raise SystemExit("Stopped. Nothing was changed.")
    if not Step(f"Switch to version {version}", ["git", "switch", "--detach", tag], cwd=ROOT).run():
        raise SystemExit("The folder could not be switched. Nothing was installed.")
    print("Starting the setup of this version.\n", flush=True)
    # With the number, it goes on with the plan. The setups of 0.1.0 and 0.1.1 show their menu.
    os.chdir(ROOT)
    # A version can need other packages, so this does not only start Python again.
    command = ["uv", "run", "--quiet", "--frozen", "--only-group", "setup"]
    os.execvp("uv", [*command, "python", "scripts/setup_gcp.py", version])


def version_file(project_id: str) -> str:
    return f"{state_bucket(project_id)}/dev/version.json"


def installed_version(project_id: str) -> dict | None:
    """The version saved by the last update, or None if it is not known."""
    try:
        version = json.loads(capture(["gcloud", "storage", "cat", version_file(project_id)]) or "")
    except json.JSONDecodeError:
        return None
    known = isinstance(version, dict) and re.fullmatch(
        r"[0-9a-f]{40,64}", str(version.get("commit"))
    )
    return version if known else None


def save_settings(project_id: str) -> bool:
    """Another computer needs these settings too.

    They hold no secrets, only the versions in Secret Manager.
    """
    copy = f"{state_bucket(project_id)}/dev/settings.tfvars"
    if capture(["gcloud", "storage", "cp", str(TFVARS_FILE), copy]) is None:
        warn("Could not save a copy of the settings in the project. Nothing was changed.")
        return False
    return True


def save_version(project_id: str, version: dict | None) -> None:
    # Without Git the old entry would be wrong, so it is replaced as well.
    saved = subprocess.run(
        ["gcloud", "storage", "cp", "-", version_file(project_id)],
        input=json.dumps(version or {}),
        check=False,
        capture_output=True,
        text=True,
    )
    if saved.returncode != 0:
        warn("Tride is updated, but its version could not be saved for the next time.")


def compare_versions(installed: dict | None, folder: dict | None) -> tuple[str, bool]:
    """The difference in words, and if this folder is older."""
    if not installed or not folder:
        return "", False
    local = "with local changes" if folder["local_changes"] else ""

    def count(start: str, end: str) -> int | None:
        found = capture(["git", "rev-list", "--count", f"{start}..{end}"], cwd=ROOT)
        return int(found) if found is not None and found.isdigit() else None

    newer = count(installed["commit"], folder["commit"])
    older = count(folder["commit"], installed["commit"])
    if newer is None or older is None:
        return "The installed version is not in this folder. It may be newer.", False
    if newer and older:
        text = "Your folder is on another branch"
    elif older:
        text = f"Your folder is older by {older} change{'s' * (older > 1)}"
    elif newer:
        text = f"Your folder is newer by {newer} change{'s' * (newer > 1)}"
    else:
        text = "Same version"
    return f"{text}, {local}" if local else text, bool(older and not newer)


def has_new_files(installed: dict | None, folder: dict | None) -> bool:
    """If the folder has another published version, or other Terraform files.

    A version can have the same images as the one before it. It still has to be installed.
    """
    if not installed or not folder or installed["commit"] == folder["commit"]:
        return False
    if folder.get("name"):
        return True
    changed = ["git", "diff", "--name-only", installed["commit"], folder["commit"], "--", "infra"]
    return bool(capture(changed, cwd=ROOT))


def show_versions(
    installed: dict | None, folder: dict | None, since: str, difference: str, to_update: str
) -> None:
    def shown(version: dict | None, missing: str) -> str:
        if not version:
            return f"[dim]{missing}[/]"
        name = f"{short_name(version)} from {version.get('date', '')}"
        return f"[bold]{escape(name)}[/]  {escape(str(version.get('title', '')))}"

    when = f"last updated {since}, " if since else ""
    rows = [
        ("Installed", shown(installed, f"{when}version not saved yet")),
        ("Your folder", shown(folder, "unknown, because this folder does not use Git")),
        ("Difference", difference),
        ("To update", to_update or "nothing, the same code already runs"),
    ]
    table = Table.grid(padding=(0, 3))
    for label, value in rows:
        if value:
            table.add_row(f"[dim]{label}[/]", value)
    console.print(table)
    print()


def show_installed(previous: dict | None, version: dict | None) -> None:
    """The last line of an update. It names the version, also when nothing had to change."""
    if not version:
        print("\nTride is up to date.")
        return
    name = escape(short_name(version))
    if previous and previous["commit"] == version["commit"]:
        console.print(f"\nTride is up to date. Installed version: [bold]{name}[/]")
        return
    if not previous:
        console.print(f"\n[green]✓ Tride [bold]{name}[/] is installed.[/]")
        return
    verb = "went back" if compare_versions(previous, version)[1] else "was updated"
    before = escape(short_name(previous))
    console.print(f"\n[green]✓ Tride {verb} from {before} to [bold]{name}[/].[/]")


def show_new_version(new: str, installed: dict | None) -> None:
    text = f"[bold]Tride {escape(new)} is available.[/]"
    if installed:
        text += f" You have {escape(short_name(installed))}."
    text += f"\nWhat is new: {REPOSITORY}/releases/tag/v{escape(new)}"
    console.print(Panel(text, border_style="green", expand=False, padding=(0, 2)))
    print()


def installation(project_id: str) -> tuple[str, list[str], str]:
    """`installed`, `unfinished` or `unknown`, the services to update, and the last change.

    Only for the menu. `find_running` protects a setup, also an unfinished one.
    """
    base = ["--project", project_id, "--quiet"]
    fields = "metadata.name,spec.template.spec.containers[0].image,status.conditions[0].lastTransitionTime"
    services = subprocess.run(
        ["gcloud", "run", "services", "list", f"--format=value({fields})", *base],
        check=False,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    if services.returncode != 0:
        # Cloud Run is turned on at the start of an installation.
        never_used = re.search(r"SERVICE_DISABLED|has not been used", services.stderr)
        return ("unfinished" if never_used else "unknown"), [], ""
    rows = [line.split("\t") for line in services.stdout.splitlines() if "\t" in line]
    images = {row[0]: row[1] for row in rows}
    since = max((row[2][:10] for row in rows if len(row) > 2), default="")
    if not SERVICE_IMAGES.keys() <= images.keys():
        return "unfinished", [], ""
    # The database update is the last step that can leave Tride unusable.
    updated = database_updated(project_id)
    if updated is None:
        return "unknown", [], ""
    if not updated:
        return "unfinished", [], ""
    tags = {app: source_tag(app) for app in IMAGE_SOURCES}
    outdated = [
        name for name, app in SERVICE_IMAGES.items() if not images[name].endswith(f":{tags[app]}")
    ]
    return "installed", outdated, since


def database_updated(project_id: str) -> bool | None:
    """If the last database update succeeded, or None if Google does not say."""
    status = "status.latestCreatedExecution.completionStatus"
    jobs = capture(
        ["gcloud", "run", "jobs", "list", f"--format=value(metadata.name,{status})"]
        + ["--project", project_id, "--quiet"]
    )
    return None if jobs is None else "migrate\tEXECUTION_SUCCEEDED" in jobs.splitlines()


def find_running(project_id: str) -> dict | None:
    """The settings of a setup in this project, or None if there is none yet.

    An unclear answer stops the script: a running setup must never look like a new one.
    """
    folder = f"{state_bucket(project_id)}/dev/"
    with console.status("Looking for an existing setup"):
        listed = subprocess.run(
            ["gcloud", "storage", "ls", folder],
            check=False,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
        if listed.returncode != 0:
            if re.search(r"404|not found|matched no objects", listed.stderr, re.I):
                return None
            warn(listed.stderr)
            raise SystemExit("Cannot check if Tride already runs in this project. Nothing changed.")
        if f"{folder}default.tfstate" not in listed.stdout:
            return None
        if f"{folder}settings.tfvars" not in listed.stdout:
            settings = {}
        else:
            text = capture(["gcloud", "storage", "cat", f"{folder}settings.tfvars"])
            if text is None:
                raise SystemExit("Cannot read the settings of the running setup. Nothing changed.")
            settings = with_new_names(parse_tfvars(text))
        if not settings.get("region"):
            place = capture(
                ["gcloud", "storage", "buckets", "describe", state_bucket(project_id)]
                + ["--format=value(location)"]
            )
            if not place:
                raise SystemExit("Cannot find the region of the running setup. Nothing changed.")
            settings["region"] = place.lower()
    return settings


def start_from_running(answers: dict, saved: dict, running: dict) -> tuple[dict, dict]:
    """The answers to start with, and the settings to compare them with."""
    project_id = answers["project_id"]
    if not is_complete(saved):
        console.print(f"\n[bold]There is already a Tride installation in {project_id}.[/]")
    if not is_complete(running):
        warn("It has no saved copy of its settings. Check every answer before you apply it.")
        return {**answers, **running}, {**saved, **running}
    differences = changed_settings(running, saved) if is_complete(saved) else []
    if differences:
        print("The settings on this computer are different:")
        show_changes(running, saved, differences)
        if choose("Which settings?", ["The running setup", "This computer"], 0) == 1:
            return {**answers, "region": running["region"]}, running
    else:
        note("Its settings are loaded.")
    return {**answers, **running} if not saved else {**saved, **running}, running


def changed_settings(before: dict, after: dict) -> list[str]:
    """Names with another value. An empty value and a missing one are the same."""
    names = list(dict.fromkeys([*before, *after]))
    return [
        name
        for name in names
        if before.get(name) != after.get(name) and (before.get(name) or after.get(name))
    ]


def show_changes(before: dict, after: dict, names: list[str]) -> None:
    def shown(name: str, value: object) -> str:
        if value in (None, "", []):
            return "[dim]empty[/]"
        return "hidden" if name in SECRET_SETTINGS else escape(str(value))

    table = Table(title="Changed settings", title_justify="left", box=SIMPLE_HEAVY)
    for column in ("Setting", "Before", "After"):
        table.add_column(column, overflow="fold")
    for name in names:
        after_text = shown(name, after.get(name))
        if name in SECRET_SETTINGS and before.get(name) and after.get(name):
            after_text = "hidden, a new value"
        table.add_row(name, shown(name, before.get(name)), after_text)
    console.print(table)


def is_complete(settings: dict) -> bool:
    return all(settings.get(key) for key in REQUIRED) and has_secret(
        settings, "iap_oauth_client_secret"
    )


# --- Does Tride work? ---

# The name, the result and an explanation. The result is None if it is not known yet.
Result = tuple[str, bool | None, str]


def run_health(project_id: str) -> int:
    """Tests the Tride that runs, whatever version this folder has. Changes nothing."""
    write_backend(project_id)
    init = ["terraform", "init", "-input=false", "-backend-config=backend.hcl", "-reconfigure"]
    if not Step("Prepare the check", init, cwd=ENV_DIR).run():
        return 1
    show_health(project_id)
    return 0


def database_policy(project_id: str) -> str:
    """`ALWAYS`, `NEVER` for a stopped database, or empty if Google does not say."""
    policy = capture(
        ["gcloud", "sql", "instances", "describe", "tride-pg"]
        + ["--format=value(settings.activationPolicy)", "--project", project_id, "--quiet"]
    )
    return (policy or "").strip()


def database_command(project_id: str, *, start: bool) -> list[str]:
    policy = "ALWAYS" if start else "NEVER"
    command = ["gcloud", "sql", "instances", "patch", "tride-pg", f"--activation-policy={policy}"]
    return [*command, "--project", project_id, "--quiet"]


def switch_database(project_id: str, *, start: bool) -> int:
    """Changes only this. `make pause` would also apply every other open change."""
    if not start:
        explain(
            "Nobody can use Tride until you resume the database, also no agents. All data "
            "stays. The disk and the load balancer still cost about 30 USD a month. There are no "
            "new backups while it is paused."
        )
        if not yes_no("Pause the database now?", default=True):
            print("Nothing was changed.")
            return 0
    write_private(LOG_FILE, "")
    label = "Resume the database" if start else "Pause the database"
    note("This can take a few minutes.")
    if not Step(label, database_command(project_id, start=start)).run():
        return 1
    if not start:
        print("\nThe database is paused. Run `make gcp` and choose Resume database to go on.")
        return 0
    return run_health(project_id)


def show_health(project_id: str) -> None:
    with console.status("Checking Tride. This takes up to two minutes."):
        results = health(project_id)
        version = installed_version(project_id)
    name = f" {escape(short_name(version))}" if version else ""
    console.print(f"\n[bold]Checking Tride{name}[/]\n")
    marks = {True: "[green]✓[/]", False: "[red]✗[/]", None: "[yellow]?[/]"}
    table = Table.grid(padding=(0, 2))
    for name, ok, text in results:
        table.add_row(marks[ok], name, escape(text))
    console.print(table)
    states = [ok for _, ok, _ in results]
    if False in states:
        warn("\nSomething is wrong. See the lines marked with ✗.")
    elif None in states:
        print("\nNot everything could be checked yet. Run `make gcp` later to check again.")
    else:
        console.print("\n[green]All checks passed.[/]")
        note("Uploads and chat are not part of this check. Try them in Tride.")


def health(project_id: str) -> list[Result]:
    url = capture(["terraform", "output", "-raw", "app_url"], cwd=ENV_DIR) or ""
    settings = load_saved()
    with ThreadPoolExecutor() as pool:
        # A test request to a private model would start a GPU, which costs much more.
        private = settings.get("use_private_inference")
        region = str(settings.get("region", ""))
        model = None if private else pool.submit(check_model, project_id, region)
        running = [
            pool.submit(check_services, project_id),
            pool.submit(check_database, project_id),
            pool.submit(check_certificate, project_id, url.removeprefix("https://")),
            pool.submit(check_web, url),
            pool.submit(check_agents, url),
        ]
        results = [check.result() for check in running]
    if results[2][1] is None:
        # Without a certificate no address can answer.
        results[3:] = [
            (name, None, "waits for the certificate") if text == NO_ANSWER else (name, ok, text)
            for name, ok, text in results[3:]
        ]
    return [*results, model.result()] if model else results


UNKNOWN = "could not be checked"
NO_ANSWER = "does not answer"


def check_services(project_id: str) -> Result:
    fields = "metadata.name,status.conditions[0].type,status.conditions[0].status"
    listed = capture(
        ["gcloud", "run", "services", "list", f"--format=value({fields})"]
        + ["--project", project_id, "--quiet"]
    )
    if listed is None:
        return "Services", None, UNKNOWN
    ready = {row.split("\t")[0] for row in listed.splitlines() if row.endswith("\tReady\tTrue")}
    broken = [name for name in SERVICE_IMAGES if name not in ready]
    if broken:
        return "Services", False, f"not ready: {', '.join(broken)}. See their logs in Cloud Run."
    return "Services", True, f"{', '.join(SERVICE_IMAGES)} are ready"


def check_database(project_id: str) -> Result:
    state = capture(
        ["gcloud", "sql", "instances", "describe", "tride-pg"]
        + ["--format=value(state,settings.activationPolicy)", "--project", project_id, "--quiet"]
    )
    updated = database_updated(project_id)
    if not state or updated is None:
        return "Database", None, UNKNOWN
    if "NEVER" in state:
        return "Database", False, "stopped. Start it with `make gcp`."
    if state.split()[0] != "RUNNABLE":
        return "Database", False, f"not running: {state.split()[0]}"
    if not updated:
        return "Database", False, "running, but its last update did not succeed"
    return "Database", True, "running, last update succeeded"


def check_certificate(project_id: str, domain: str) -> Result:
    listed = capture(
        ["gcloud", "compute", "ssl-certificates", "list"]
        + ["--format=value(managed.status,managed.domains)", "--project", project_id, "--quiet"]
    )
    if listed is None or not domain:
        return "Certificate", None, UNKNOWN
    found = [row.split("\t")[0] for row in listed.splitlines() if row.endswith(f"\t{domain}")]
    if "ACTIVE" in found:
        return "Certificate", True, f"active for {domain}"
    if "PROVISIONING" in found:
        return "Certificate", None, "Google is preparing it, which can take up to an hour"
    return "Certificate", False, f"{found[0] if found else 'missing'} for {domain}"


def check_model(project_id: str, region: str) -> Result:
    """Tride sends the request, because only it has the right network and account."""
    place = ["--project", project_id, "--region", region, "--quiet"]
    jobs = capture(["gcloud", "run", "jobs", "list", "--format=value(metadata.name)", *place])
    if jobs is None:
        return "Model", None, UNKNOWN
    if "check-model" not in jobs.split():
        return "Model", None, "can be checked after the next update"
    if capture(["gcloud", "run", "jobs", "execute", "check-model", "--wait", *place]) is None:
        return "Model", False, "does not answer. See the logs of the job check-model in Cloud Run."
    return "Model", True, "answers a test request"


def ask_address(url: str) -> tuple[int, str]:
    """The status code and the address it redirects to. 0 means no answer."""
    form = "%{http_code} %{redirect_url}"
    # A sleeping service can need 20 seconds.
    answer = capture(["curl", "-s", "-o", "/dev/null", "--max-time", "60", "-w", form, url])
    code, _, target = (answer or "").partition(" ")
    return int(code) if code.isdigit() else 0, target


def check_web(url: str) -> Result:
    if not url:
        return "Web address", None, UNKNOWN
    code, target = ask_address(url)
    if code == 302 and target.startswith("https://accounts.google.com/"):
        return "Web address", True, "asks for the Google sign-in"
    if 200 <= code < 300:
        return "Web address", False, "opens without the Google sign-in"
    return "Web address", False, f"unexpected answer {code}" if code else NO_ANSWER


def check_agents(url: str) -> Result:
    if not url:
        return "Agent address", None, UNKNOWN
    code, _ = ask_address(f"{url}/mcp")
    if code == 401:
        return "Agent address", True, "answers, and refuses requests without a login"
    if 200 <= code < 300:
        return "Agent address", False, "answers requests without a login"
    return "Agent address", False, f"unexpected answer {code}" if code else NO_ANSWER


# --- Questions ---

# The number is the step of a new installation.
PARTS = {
    "region": (2, "Region"),
    "size": (3, "Size"),
    "options": (4, "Options"),
    "sign-in": (5, "Google sign-in (IAP)"),
    "people": (6, "People"),
    "model": (7, "Model"),
}


# Each entry is the name, the text in the menu and the start of its settings.
MENU = {
    "Configuration": [
        ("people", "People and admin", ("iap_allowed_members", "bootstrap_admin_email")),
        ("sign-in", "Google sign-in client", ("iap_oauth_",)),
        ("model", "Model", (*MODELS, "openai_", "custom_", "cloud_")),
        ("drive", "Google Drive client", ("google_drive_client",)),
        ("alerts", "Alert email", ("alert_email",)),
    ],
    "Infrastructure": [
        ("region", "Region", ("region",)),
        ("size", "Database size", ("database_",)),
        ("domain", "Own domain", ("app_domain",)),
    ],
}


EMAIL = r"[^@\s\"]+@[^@\s\"]+\.[^@\s\"]+"


class GoBack(Exception):
    """Somebody pressed Esc in a question."""


def change_settings(answers: dict, before: dict, *, is_running: bool) -> bool:
    """Any number of changes, and then one plan for all of them. False to go back."""
    _, outdated, _, installed, _, _ = look_up(str(answers["project_id"]))
    if outdated or has_new_files(installed, folder_version()):
        # Without this, one new email would build images for minutes without a word.
        print()
        warn("This folder has other code than the running Tride. Applying settings also")
        warn("installs that code. New images take up to 15 minutes to build.")
    last = "people"
    while True:
        last = ask_setting(answers, before, last, is_running=is_running)
        changes = changed_settings(before, answers)
        if last == "apply":
            if not changes:
                note("\nNo settings changed yet.")
            elif confirm_changes(before, answers):
                return True
            last = "people"
        elif last == "back":
            if not changes or yes_no(f"Discard {count(changes)}?", default=False):
                return False
            last = "people"
        else:
            _, name, _ = next(e for entries in MENU.values() for e in entries if e[0] == last)
            title(None, name)
            note("Esc goes back and keeps this setting as it was.")
            # Half of the answers must not stay when somebody goes back.
            draft = dict(answers)
            try:
                with esc_goes_back():
                    ask_part(last, draft, before, is_running=is_running)
            except GoBack:
                continue
            answers.clear()
            answers.update(draft)
            save_cache(answers)


def ask_setting(answers: dict, before: dict, last: str, *, is_running: bool) -> str:
    """The setting to change, `apply` or `back`."""
    changes = changed_settings(before, answers)
    choices: list[questionary.Choice] = []
    # One key each, also after 9.
    keys = iter("1234567890abc")

    def add(value: str, text: str, *more: tuple[str, str]) -> None:
        key = next(keys)
        choices.append(
            questionary.Choice([("", f"{key}) {text}"), *more], value=value, shortcut_key=key)
        )

    for group, entries in MENU.items():
        choices.append(questionary.Separator(f"\n   {group}"))
        for part, name, settings in entries:
            # The data would not move to another region with it.
            if part == "region" and is_running:
                continue
            # Older setups have it here. In others, an admin sets it up in Tride.
            drive = "google_drive_client_id"
            if part == "drive" and not (before.get(drive) or answers.get(drive)):
                continue
            value = (
                ("fg:ansiyellow", "changed")
                if any(change.startswith(settings) for change in changes)
                else ("fg:ansibrightblack", shown_value(part, answers))
            )
            add(part, f"{name:<24}", value)
    choices.append(questionary.Separator(" "))
    add("apply", "Review and apply", ("fg:ansiyellow", f"  {count(changes)}" if changes else ""))
    add("back", "Back")
    choices.append(questionary.Separator("\n   Less common settings are in terraform.tfvars."))
    question = questionary.select(
        "What do you want to change? You can change several and apply them together.",
        choices=choices,
        default=next(choice for choice in choices if choice.value == last),
        use_shortcuts=True,
        instruction=GAP,
    )
    # The heading of the setting follows. The old line would show the value before the change.
    question.application.erase_when_done = True
    print()
    try:
        with esc_goes_back():
            return ask(question)
    except GoBack:
        return "back"


def shown_value(part: str, answers: dict) -> str:
    """What is set now, short enough for the menu."""
    people = answers.get("iap_allowed_members") or []
    if part == "people":
        first = str(people[0]).removeprefix("user:") if people else ""
        return f"{first} and {len(people) - 1} more" if len(people) > 1 else first
    if part in ("sign-in", "drive"):
        return "set"
    if part == "model":
        return model_name(answers)
    if part == "size":
        return size_name(answers)
    if part == "alerts":
        return str(answers.get("alert_email") or "same as the admin")
    if part == "domain":
        return str(answers.get("app_domain") or "free nip.io address")
    return str(answers.get(part, ""))


def count(changes: list[str]) -> str:
    return f"{len(changes)} changed setting{'' if len(changes) == 1 else 's'}"


def confirm_changes(before: dict, answers: dict) -> bool:
    changes = changed_settings(before, answers)
    if not changes:
        note("\nNo settings changed.")
        return True
    show_changes(before, answers, changes)
    return yes_no("Save these changes?", default=True)


def ask_everything(answers: dict, before: dict, *, is_running: bool) -> None:
    save_cache(answers)
    for part, (number, name) in PARTS.items():
        title(number, name)
        ask_part(part, answers, before, is_running=is_running)
        save_cache(answers)


def ask_part(part: str, answers: dict, before: dict, *, is_running: bool) -> None:
    if part == "region":
        ask_place(answers, is_running=is_running)
    elif part == "size":
        answers.update(ask_size(answers))
    elif part == "options":
        ask_options(answers)
    elif part == "domain":
        ask_domain(answers)
    elif part == "drive":
        ask_drive(answers)
    elif part == "alerts":
        ask_alerts(answers)
    elif part == "sign-in":
        ask_iap_client(answers, in_organization(answers["project_id"]))
    elif part == "people":
        ask_people(answers, in_organization(answers["project_id"]))
    elif part == "model":
        ask_model(answers, before if is_running else {})


def ask_alerts(answers: dict) -> None:
    explain(
        "Google Cloud sends an email when Tride gives up on a background job. Leave it empty to "
        "use the email of the admin."
    )
    answers["alert_email"] = ask_valid(
        "Alert email",
        str(answers.get("alert_email") or ""),
        rf"({EMAIL})?",
        "Enter an email address, or leave it empty.",
    )


def ask_place(answers: dict, *, is_running: bool) -> None:
    if is_running:
        explain(
            f"Tride runs in {answers['region']}. The region of a running setup cannot change, "
            "because the data would not move with it. For another region, set up a new project."
        )
    else:
        explain(
            "The region is the place where Google runs Tride and stores your data.",
            {
                "Stays there": "The database with all document text, uploaded files, backups, "
                "passwords and keys, and logs of the last 30 days.",
                "Gemini": "Answers questions and reads documents in a wider area: in the EU for "
                "an EU region, in the US for a US region. For any other region it can be "
                "anywhere in the world.",
                "Worldwide": "The load balancer and Google sign-in. Requests pass through them "
                "on the way to your region.",
                "How to choose": "Take an EU region if you store personal data of people in the "
                "EU. Otherwise take the one closest to your team, because it answers faster.",
                "Later": "The region cannot change after the setup.",
            },
        )
        answers["region"] = ask_region(str(answers.get("region", "")))


def ask_project(saved: str) -> str:
    explain(
        "A Google Cloud project holds everything that Tride creates, and gets its own bill.",
        {
            "Best choice": "A project only for Tride. Then you see its cost separately, and "
            "nothing else is affected.",
            "Billing": "The project needs a billing account. The next step helps to connect one.",
        },
    )
    with console.status("Loading your projects"):
        listed = capture(["gcloud", "projects", "list", "--format=json(projectId,name)"])
    projects = [(p["projectId"], p.get("name", "")) for p in json.loads(listed or "[]")]
    ids = [project_id for project_id, _ in projects]
    options = [f"{project_id} ({name})" for project_id, name in projects]
    default = ids.index(saved) if saved in ids else len(options)
    picked = choose("Which project?", [*options, "Create a new project"], default)
    if picked < len(ids):
        project_id = ids[picked]
    else:
        project_id = ask_valid(
            "ID of the new project (it cannot change later)",
            "" if saved in ids else saved,
            r"[a-z][a-z0-9-]{4,28}[a-z0-9]",
            "Use 6 to 30 lowercase letters, digits and dashes. Start with a letter.",
        )
        run(["gcloud", "projects", "create", project_id, "--name=Tride"], check=True)
    ensure_project(project_id)
    return project_id


def ensure_project(project_id: str) -> None:
    """Every paid service needs billing. Without it, Terraform fails halfway."""
    describe = ["gcloud", "billing", "projects", "describe", project_id]
    with console.status("Checking billing"):
        enabled = capture([*describe, "--format=value(billingEnabled)"])
    if enabled is None:
        raise SystemExit(f"Cannot open the project {project_id} with this Google account.")
    if enabled == "True":
        return
    listed = capture(
        ["gcloud", "billing", "accounts", "list", "--filter=open=true", "--format=json"]
    )
    accounts = json.loads(listed or "[]")
    if not accounts:
        raise SystemExit(
            "No open billing account. Create one: https://console.cloud.google.com/billing"
        )
    explain("This project has no billing account yet. Connecting one costs nothing.")
    names = [account["displayName"] for account in accounts]
    picked = choose("Which billing account?", [*names, "Stop"], 0)
    if picked == len(accounts):
        raise SystemExit("Stopped. Nothing was connected.")
    account_id = accounts[picked]["name"].split("/")[-1]
    if not run(
        ["gcloud", "billing", "projects", "link", project_id, f"--billing-account={account_id}"]
    ):
        raise SystemExit(
            "Billing was not connected. If the message above mentions a quota, this billing account\n"
            f"has too many projects. Disconnect one or ask for more: {BILLING_LIMIT_URL}"
        )


def ask_region(saved: str) -> str:
    names = [region for region, _ in REGIONS]
    options = [f"{place:<16} {region}" for region, place in REGIONS]
    default = names.index(saved) if saved in names else (len(names) if saved else 0)
    picked = choose("Where should Tride run?", [*options, "Another region"], default)
    region = (
        names[picked]
        if picked < len(names)
        else ask_valid(
            "Name of the region", saved, r"[a-z]+-[a-z]+\d+", "Use a name like europe-west1."
        )
    )
    if saved and region != saved:
        note(f"Changed from {saved}.")
    return region


def monthly_price(size: dict) -> int:
    """Rounded to 5, because it is only an estimate."""
    exact = size["database_price"] + size.get("disk_price", DISK_PRICE) + ENTRY_PRICE
    return 5 * round(exact / 5)


def size_table() -> Table:
    # Every cell fits on one line in a window of 80 characters.
    table = Table(box=SIMPLE_HEAD, pad_edge=False, padding=(0, 3, 0, 0))
    table.add_column("", no_wrap=True)
    for size in SIZES:
        table.add_column(size["name"], no_wrap=True)
    groups = [
        [("[bold]Best for[/]", [size["best_for"] for size in SIZES])],
        [
            (
                "[bold]Price a month[/]",
                [f"[bold]about {monthly_price(size)} USD[/]" for size in SIZES],
            ),
            ("  Database", [f"{size['database_price']} USD" for size in SIZES]),
            ("  Disk, 20 GB", [f"{size.get('disk_price', DISK_PRICE)} USD" for size in SIZES]),
            ("  Load balancer", [f"{ENTRY_PRICE} USD"] * len(SIZES)),
        ],
        [
            ("[bold]Processor[/]", [size["processor"] for size in SIZES]),
            ("[bold]Memory[/]", [size["memory"] for size in SIZES]),
        ],
        [
            ("[bold]If a zone fails[/]", [size["outage"] for size in SIZES]),
            ("[bold]Uptime promise[/]", [size["promise"] for size in SIZES]),
        ],
    ]
    for group in groups:
        for name, cells in group:
            table.add_row(name, *cells)
        table.add_section()
    return table


def ask_size(answers: dict) -> dict:
    explain("The database stores your documents and is the largest part of the price.")
    console.print(size_table())
    explain(
        "",
        {
            "HA": "High availability: a second database takes over if one fails.",
            "Zone": "One Google data center area.",
            "Backups": "Daily, kept for 7 days, and before updates.",
            "Costs extra": "Model use, stored files and server time.",
            "Save money": "`make gcp` can pause the database: about 30 USD a month.",
            "Later": "You can change the size, with a short restart.",
        },
    )
    options = [
        f"{size['name']}, about {monthly_price(size)} USD a month"
        + (" (recommended)" if size["name"] == RECOMMENDED_SIZE else "")
        for size in SIZES
    ]
    current = {key: answers.get(key) for key in SIZES[0]["settings"]}
    saved = next((i for i, size in enumerate(SIZES) if size["settings"] == current), None)
    custom = bool(answers.get("database_tier")) and saved is None
    if custom:
        options.append(f"Keep {answers['database_tier']}")
    picked = choose(
        "Which size?", options, len(SIZES) if custom else (1 if saved is None else saved)
    )
    size = dict(SIZES[picked]["settings"]) if picked < len(SIZES) else {}
    return size


def ask_options(answers: dict) -> None:
    """Optional parts. Removing one that is in use needs a second answer."""
    explain(
        "Some protections are part of every setup. The domain is your choice, now or later.",
        {
            "Always on": "Google sign-in (IAP), data protection, daily backups and request "
            "limits for agents.",
            "Own domain": "An address like tride.example.com. You add one DNS record at the "
            "end. Without it, Tride gets a free address like tride-1-2-3-4.nip.io.",
        },
    )
    # Not a question. Only somebody who removes the whole setup turns it off, by hand.
    answers["deletion_protection"] = True
    ask_domain(answers)
    ask_drive(answers)


def ask_domain(answers: dict) -> None:
    if keep_or_use(
        "Use your own domain?",
        "Own domain",
        used=bool(answers.get("app_domain")),
        lost="The current address and all links to it stop working.",
    ):
        answers["app_domain"] = ask_valid(
            "Your domain",
            str(answers.get("app_domain", "")),
            r"([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}",
            "Enter only the name, like tride.example.com.",
        )
    else:
        answers["app_domain"] = ""


def ask_drive(answers: dict) -> None:
    # Admins set it up in Tride. Older setups have it here, and that wins over Tride.
    if answers.get("google_drive_client_id") and not keep_or_use(
        "Keep the Google Drive client in this setup?",
        "Google Drive in this setup",
        used=True,
        lost="Connected folders stop syncing until an admin enters the same client in Tride, under "
        "Administration, Apps. Have its client ID and secret ready.",
    ):
        answers.update(google_drive_client_id="", google_drive_client_secret_version="")
        answers.pop("google_drive_client_secret", None)
    if answers.get("google_drive_client_id"):
        ask_secret(answers, "Google Drive client secret", "google_drive_client_secret")


def keep_or_use(question: str, name: str, *, used: bool, lost: str) -> bool:
    if yes_no(question, default=used):
        return True
    if not used:
        return False
    warn(f"\n{name} is in use. {lost}")
    return not yes_no(f"Turn off {name}?", default=False)


def in_organization(project_id: str) -> bool:
    """Only a project of a Google organization can have an Internal app."""
    with console.status("Checking the organization"):
        parent = capture(
            ["gcloud", "projects", "describe", project_id, "--format=value(parent.type)"]
        )
    return parent in ("organization", "folder")


def ask_iap_client(answers: dict, organization: bool) -> None:
    project_id = answers["project_id"]
    base = "https://console.cloud.google.com/auth"
    explain(
        "Identity-Aware Proxy (IAP) is Google's check in front of Tride. Only people you allow "
        "get through to it in the browser. It needs a "
        "login client, which Google only lets you create by hand. It takes about three minutes."
    )
    print("1. Name the app, for example Tride, and choose who can use it:")
    print(f"   {base}/branding?project={project_id}\n")
    if organization:
        print("   Choose Internal. Then only people of your Google organization can sign in.")
        print("   Take External only if people from outside need access.\n")
    else:
        print("   Choose External. Internal needs a project that belongs to a Google organization.")
        print("   Only people you allow in the next step can sign in.")
        print("   If Google blocks one of them, add the person as a test user:")
        print(f"   {base}/audience?project={project_id}\n")
    print("2. Create a client. Choose the type Web application:")
    print(f"   {base}/clients?project={project_id}\n")
    note("Project not found? Check which Google account the browser uses, or reload the page.")
    client_id = ask_valid(
        "Client ID",
        str(answers.get("iap_oauth_client_id", "")),
        r"[\w-]+\.apps\.googleusercontent\.com",
        "It ends with .apps.googleusercontent.com.",
    )
    answers["iap_oauth_client_id"] = client_id
    print("\n3. Open the client, add this under Authorized redirect URIs, and save:")
    print(f"   https://iap.googleapis.com/v1/oauth/clientIds/{client_id}:handleRedirect\n")
    note("The secret is saved in Secret Manager of your project. You do not see it while typing.")
    ask_secret(answers, "Client secret", "iap_oauth_client_secret")


def ask_people(answers: dict, organization: bool) -> None:
    me = capture(["gcloud", "config", "get-value", "account"]) or ""
    company = {"A whole company": "domain:example.com"}
    others = {"One person": "anna@example.com", "A Google group": "group:team@example.com"}
    if organization:
        domain = f"domain:{me.rpartition('@')[2]}"
        company = {"Your company": f"{to_member(domain) or 'domain:example.com'} (recommended)"}
    explain(
        "Only these people can open Tride in the browser. Separate them with commas.",
        {**company, **others} if organization else {**others, **company},
    )
    if organization:
        note("With the company domain, you do not need to come back here for each new colleague.")
    note("They still need an invitation in Tride, and see only the projects they are invited to.\n")
    default = ", ".join(answers.get("iap_allowed_members") or [me])
    while True:
        members = [
            to_member(item)
            for item in prompt("Who may open Tride?", default).split(",")
            if item.strip()
        ]
        if members and all(members):
            break
        print("Use emails, domain:NAME or group:EMAIL. For Gmail, enter each email.")
    answers["iap_allowed_members"] = members
    explain(
        "The admin signs in first, creates projects and can invite new people. Only this email "
        "can become the first admin."
    )
    answers["bootstrap_admin_email"] = ask_valid(
        "Admin email",
        str(answers.get("bootstrap_admin_email") or me),
        EMAIL,
        "Enter an email address.",
    )


def to_member(text: str) -> str:
    """An IAM member, or an empty string if the text is not one."""
    text = text.strip()
    if re.fullmatch(r"(user|group|serviceAccount):[^@\s\"]+@[^@\s\"]+", text):
        return text
    if re.fullmatch(r"domain:[\w.-]+\.\w+", text):
        # Gmail belongs to nobody's company, so it cannot be a domain here.
        return "" if text.lower() in ("domain:gmail.com", "domain:googlemail.com") else text
    return f"user:{text}" if re.fullmatch(r"[^@:\s\"]+@[^@\s\"]+\.[^@\s\"]+", text) else ""


def ask_model(answers: dict, running: dict) -> None:
    if answers.get("use_private_inference"):
        print("Keeping the private model servers from your settings.")
        return
    explain(
        "Three models read your documents, answer in the web chat and make small decisions. Agents "
        "such as Codex or Claude Code use their own model and get the search results from Tride.",
        {
            "Gemini": "Runs in your Google Cloud project, in the area of your region. No API key, "
            "and it is on the same bill.",
            "OpenAI": "Needs an API key and gets the text of your documents.",
            "Your own server": "For example vLLM. It needs an OpenAI-compatible API.",
        },
    )
    sets = ["Gemini", "OpenAI"]
    current = {provider_of(name, answers) for name in MODELS}
    default = sets.index(*current) if len(current) == 1 and current <= set(sets) else 3
    if "Your own server" in current:
        default = 2
    picked = choose(
        "Which models?",
        [
            "Gemini (recommended)",
            "OpenAI",
            "Your own server",
            "Mix providers, choose each model yourself",
        ],
        default,
    )
    # The stored documents only fit the model that prepared them for search.
    names = [name for name in MODELS if not (running and name == "embedding_model")]
    if picked < len(sets):
        others = [name for name in names if provider_of(name, answers) != sets[picked]]
        for name in others:
            answers[name] = next(m for m, p in MODELS[name].items() if p == sets[picked])
    elif picked == 2:
        ask_own_server(answers, names)
    else:
        for name in names:
            ask_one_model(answers, name)
    if running:
        kept = answers.get("embedding_model") or next(iter(MODELS["embedding_model"]))
        note(f"Search keeps {kept}, because your documents were prepared with it.")
    if any(provider_of(name, answers) == "OpenAI" for name in MODELS):
        if str(answers["region"]).startswith("europe-"):
            warn("OpenAI can process the text of your documents outside the EU.")
        ask_secret(answers, "OpenAI API key", "openai_api_key")


def ask_one_model(answers: dict, name: str) -> None:
    labels = {
        "base_model": "Which model writes the answers?",
        "embedding_model": "Which model makes your documents searchable?",
        "decision_model": "Which model makes the small decisions?",
    }
    models = list(MODELS[name])
    options = [f"{provider} ({model})" for model, provider in MODELS[name].items()]
    options[0] += ", recommended"
    if name == "decision_model":
        models.append("off")
        options.append("None, the chat searches for every message")
    current = str(answers.get(name) or "") or next(
        (m for m, provider in MODELS[name].items() if provider == provider_of(name, answers)), "off"
    )
    if current not in models:
        models.append(current)
        options.append(f"Keep {current}")
    picked = choose(labels[name], options, models.index(current))
    if models[picked] != current:
        answers[name] = models[picked]


def ask_own_server(answers: dict, names: list[str]) -> None:
    answers["custom_base_url"] = prompt_required(
        "Address of your server", str(answers.get("custom_base_url") or "https://")
    )
    for name, label in (("base_model", "Answer model"), ("embedding_model", "Embedding model")):
        if name in names:
            saved = str(answers.get(name) or "")
            default = saved.removeprefix("custom/") if saved.startswith("custom/") else ""
            answers[name] = f"custom/{prompt_required(label, default).removeprefix('custom/')}"
    # No text goes to another provider without a choice.
    answers["decision_model"] = "off"
    if not answers.get("custom_google_auth"):
        ask_secret(answers, "API key of your server", "custom_api_key")
        if answers.get("custom_embedding_base_url"):
            ask_secret(answers, "API key for the embedding model", "custom_embedding_api_key")
    print("Another address for the embedding model: see terraform.tfvars.example.")


def provider_of(name: str, answers: dict) -> str:
    model = str(answers.get(name) or "")
    if not model and name == "decision_model":
        # It follows the base model.
        provider = provider_of("base_model", answers)
        return provider if provider in ("Gemini", "OpenAI") else ""
    prefix, _, rest = (model or next(iter(MODELS[name]))).partition("/")
    named = {"gemini": "Gemini", "openai": "OpenAI", "custom": "Your own server"}
    return named.get(prefix, "") if rest else MODELS[name].get(prefix, "")


# --- Saving ---


def load_saved() -> dict:
    if not TFVARS_FILE.exists():
        return {}
    return with_new_names(parse_tfvars(TFVARS_FILE.read_text(encoding="utf-8")))


def with_new_names(saved: dict) -> dict:
    """Model settings from before 0.6.0. Losing them would send text to Gemini without a choice."""
    if saved.get("cloud_model_provider") == "openai_compat" and "base_model" not in saved:
        raise SystemExit(
            "The model settings have new names since 0.6.0. Set base_model, embedding_model and "
            f"decision_model in {TFVARS_FILE}, as described in Model Providers."
        )
    if "cloud_decision_model" in saved:
        saved.setdefault("decision_model", saved["cloud_decision_model"])
    return saved


def load_unfinished() -> dict:
    """Answers of a stopped run. Older versions of this script left the file behind."""
    if not CACHE_FILE.exists() or (
        TFVARS_FILE.exists() and CACHE_FILE.stat().st_mtime < TFVARS_FILE.stat().st_mtime
    ):
        return {}
    try:
        cached = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    return cached if isinstance(cached, dict) else {}


def parse_tfvars(text: str) -> dict:
    values: dict = {}
    for key, raw in re.findall(r"^(\w+)\s*=\s*(.+)$", text, flags=re.MULTILINE):
        raw = raw.strip()
        if raw.startswith("["):
            values[key] = [_unescape(item) for item in re.findall(r'"((?:[^"\\]|\\.)*)"', raw)]
        elif match := re.match(r'"((?:[^"\\]|\\.)*)"', raw):
            values[key] = _unescape(match.group(1))
        elif match := re.match(r"(true|false)\b", raw):
            values[key] = match.group(1) == "true"
        elif match := re.match(r"-?\d+", raw):
            values[key] = int(match.group())
    return values


def write_tfvars(answers: dict) -> None:
    """Every known setting is kept, also those that this script does not ask about."""
    known = set(
        re.findall(
            r'^variable "(\w+)"', (ENV_DIR / "variables.tf").read_text(encoding="utf-8"), re.M
        )
    )
    previous = load_saved().get("project_id")
    if previous and previous != answers["project_id"]:
        # Terraform reads only terraform.tfvars, so this file waits for its project.
        aside = ENV_DIR / f"{previous}.tfvars"
        TFVARS_FILE.replace(aside)
        note(f"The settings of {previous} are kept in {aside.name}.")
    lines = ["# Written by `make gcp`. Your own changes are kept."]
    lines += [f"{key} = {hcl(value)}" for key, value in answers.items() if key in known]
    write_private(TFVARS_FILE, "\n".join(lines) + "\n")


def write_backend(project_id: str) -> None:
    bucket = state_bucket(project_id).removeprefix("gs://")
    BACKEND_FILE.write_text(f'bucket = "{bucket}"\nprefix = "dev"\n', encoding="utf-8")


def state_bucket(project_id: str) -> str:
    return f"gs://{project_id}-terraform-state"


def save_cache(answers: dict) -> None:
    kept = {name: value for name, value in answers.items() if name not in SECRET_SETTINGS}
    write_private(CACHE_FILE, json.dumps(kept, indent=2) + "\n")


def write_private(path: Path, text: str) -> None:
    """Only the owner may read these files, from the first byte."""
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text(text, encoding="utf-8")


def hcl(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(hcl(item) for item in value) + "]"
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return '"' + text.replace("${", "$${").replace("%{", "%%{") + '"'


def _unescape(value: str) -> str:
    value = value.replace("$${", "${").replace("%%{", "%{")
    return re.sub(r"\\(.)", r"\1", value)


# --- Cloud ---


LOGINS = {
    "Google Cloud": ["auth", "login"],
    "Terraform": ["auth", "application-default", "login"],
}


def missing_logins() -> list[str]:
    for tool, url in (
        ("gcloud", "https://cloud.google.com/sdk/docs/install"),
        ("terraform", "https://developer.hashicorp.com/terraform/install"),
    ):
        if capture([tool, "version"]) is None:
            raise SystemExit(f"{tool} is missing or does not work. Install it: {url}")
    # Older versions save every value they use in the state, also secrets.
    found = re.search(r"v(\d+)\.(\d+)", capture(["terraform", "version"]) or "")
    if found and (int(found[1]), int(found[2])) < (1, 11):
        raise SystemExit(
            f"Terraform {found[1]}.{found[2]} is too old. Tride needs 1.11 or newer: "
            "https://developer.hashicorp.com/terraform/install"
        )
    # Every login has a matching command that prints its token.
    return [
        name
        for name, login in LOGINS.items()
        if capture(["gcloud", *login[:-1], "print-access-token"]) is None
    ]


def log_in(names: list[str]) -> None:
    for name in names:
        print(f"The {name} login is missing or expired.")
        if not yes_no("Open the browser to sign in?", default=True):
            raise SystemExit("Stopped. Sign in first.")
        run(["gcloud", *LOGINS[name]], check=True)


def ensure_bootstrap_apis(project_id: str) -> None:
    """The setup and Terraform need these before Terraform can turn on the others."""
    services = ["cloudresourcemanager", "serviceusage", "iam", "storage", "secretmanager"]
    names = [f"{service}.googleapis.com" for service in services]
    run(["gcloud", "services", "enable", *names, "--project", project_id], check=True)


def ensure_state_bucket(project_id: str, region: str) -> None:
    bucket = state_bucket(project_id)
    if capture(["gcloud", "storage", "buckets", "describe", bucket]) is None:
        run(
            [
                "gcloud",
                "storage",
                "buckets",
                "create",
                bucket,
                "--project",
                project_id,
                "--location",
                region,
                "--uniform-bucket-level-access",
                "--public-access-prevention",
            ],
            check=True,
        )
    run(["gcloud", "storage", "buckets", "update", bucket, "--versioning"], check=True)
    # Google lets everybody with the project role Viewer read a new bucket.
    viewers = f"projectViewer:{project_id}"
    policy = capture(["gcloud", "storage", "buckets", "get-iam-policy", bucket, "--format=json"])
    for binding in json.loads(policy or "{}").get("bindings", []):
        if viewers in binding.get("members", []):
            command = ["gcloud", "storage", "buckets", "remove-iam-policy-binding", bucket]
            who = [f"--member={viewers}", f"--role={binding['role']}"]
            if capture([*command, *who]) is None:
                warn(f"Could not close {bucket} for the project role Viewer.")


def remove_old_copies(project_id: str) -> None:
    """Older versions of Tride wrote secrets into the settings and the Terraform state.

    The bucket keeps every earlier version of these files. Only their newest one stays, once.
    """
    bucket = state_bucket(project_id)
    mark = "tride-secrets=removed"
    described = capture(["gcloud", "storage", "buckets", "describe", bucket, "--format=json"])
    labels = (json.loads(described or "{}") or {}).get("labels") or {}
    if labels.get("tride-secrets") == "removed":
        return
    with console.status("Removing old copies of the settings"):
        old: list[str] | None = []
        for name in ("default.tfstate", "settings.tfvars"):
            file = f"{bucket}/dev/{name}"
            listed = capture(["gcloud", "storage", "ls", "--all-versions", file])
            if listed is None or old is None:
                old = None
                continue
            # The number after # grows with every version.
            versions = [line for line in listed.splitlines() if line.startswith(f"{file}#")]
            versions.sort(key=lambda url: int(url.rpartition("#")[2]))
            old += versions[:-1]
        done = old is not None and (
            not old or capture(["gcloud", "storage", "rm", *old]) is not None
        )
        if done:
            capture(["gcloud", "storage", "buckets", "update", bucket, f"--update-labels={mark}"])
    if not done:
        warn("Old copies of the settings could not be removed. The next `make gcp` tries again.")


# --- Secrets ---


def has_secret(settings: dict, setting: str) -> bool:
    """If it is in Secret Manager, or still in the settings of an older version."""
    return bool(settings.get(f"{setting}_version") or settings.get(setting))


def store_secrets(project_id: str, region: str, answers: dict) -> None:
    """Moves every secret into Secret Manager, so the settings only name its version.

    This also covers a secret that somebody wrote into the settings by hand.
    """
    # From an older version or by hand, not typed just now.
    in_file = [name for name in ENTERED_SECRETS if load_saved().get(name)]
    with console.status("Saving the secrets in Secret Manager"):
        for setting, name in ENTERED_SECRETS.items():
            value = str(answers.pop(setting, None) or "")
            if value:
                version = save_secret(project_id, region, name, value)
                answers[f"{setting}_version"] = version
        for setting, name in GENERATED_SECRETS.items():
            value = str(answers.pop(setting, None) or "")
            if value or newest_version(project_id, name) in (None, ""):
                save_secret(project_id, region, name, value or secrets.token_urlsafe(48))
    if in_file:
        note("\nYour secrets moved from the settings file to Secret Manager.")
        note("They were readable in that file, so it is safer to replace them: create a new secret")
        note("at the provider, then run `make gcp` and choose Change settings.")


def save_secret(project_id: str, region: str, name: str, value: str) -> str:
    """The version that holds this value. A value that is already saved gets no new version."""
    place = ["--project", project_id]
    newest = newest_version(project_id, name)
    if newest is None:
        # Automatic replication may store the secret anywhere in the world.
        stored_in = (
            ["--replication-policy=user-managed", f"--locations={region}"]
            if region.startswith("europe-")
            else ["--replication-policy=automatic"]
        )
        secret_manager(["create", name, *stored_in, *place])
    elif newest and secret_manager(["versions", "access", newest, f"--secret={name}", *place]) == (
        value
    ):
        return newest
    added = secret_manager(
        ["versions", "add", name, "--data-file=-", "--format=value(name)", *place], value
    )
    version = added.strip().rpartition("/")[2]
    if not version.isdigit():
        raise SystemExit(f"Secret Manager did not confirm the new version of {name}.")
    return version


def newest_version(project_id: str, name: str) -> str | None:
    """The number, empty without a version, or None if the secret does not exist.

    Any other answer stops the script. A secret must never look like a missing one, because a new
    value would replace it.
    """
    command = ["versions", "list", name, "--sort-by=~createTime", "--limit=1"]
    listed = secret_manager(
        [*command, "--format=value(name,state)", "--project", project_id], missing_is_none=True
    )
    if not listed:
        return listed
    number, _, state = listed.strip().partition("\t")
    if state.lower() != "enabled":
        raise SystemExit(
            f"The newest version of the secret {name} is {state.lower()}. Turn it on in Secret "
            "Manager and run `make gcp` again."
        )
    return number.rpartition("/")[2]


def secret_manager(
    command: list[str], value: str | None = None, *, missing_is_none: bool = False
) -> str | None:
    """Runs `gcloud secrets`. A value goes through its input, where no other program sees it."""
    for wait in (5, 10, 20, 30, 0):
        result = subprocess.run(
            ["gcloud", "secrets", *command],
            input=value or "",
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return result.stdout if command[:2] == ["versions", "access"] else result.stdout.strip()
        if missing_is_none and "NOT_FOUND" in result.stderr:
            return None
        # Google needs a moment after the service was turned on.
        if not wait or not re.search(r"SERVICE_DISABLED|has not been used", result.stderr):
            break
        time.sleep(wait)
    warn(result.stderr)
    raise SystemExit("Secret Manager did not answer as expected. Nothing else was changed.")


def source_tag(app: str, sources: tuple[str, ...] = ()) -> str:
    """The same source code always gives the same tag, so finished images are found again."""
    digest = hashlib.sha256()
    for source in sources or IMAGE_SOURCES[app]:
        path = ROOT / source
        for file in [path] if path.is_file() else sorted(path.rglob("*")):
            name = file.relative_to(ROOT)
            if not file.is_file() or NOT_SOURCE & set(name.parts) or file.suffix == ".tsbuildinfo":
                continue
            digest.update(f"{name}\0".encode())
            digest.update(hashlib.sha256(file.read_bytes()).digest())
    return f"src-{digest.hexdigest()[:16]}"


def image_name(app: str, tag: str, project_id: str, region: str) -> str:
    return f"{region}-docker.pkg.dev/{project_id}/tride/{app}:{tag}"


def deployed_images(kind: str, field: str, project_id: str, region: str) -> dict[str, str]:
    """The image of every Cloud Run service or job that exists."""
    command = ["gcloud", "run", kind, "list", f"--format=value(metadata.name,{field})"]
    listed = capture([*command, "--region", region, "--project", project_id])
    if listed is None:
        raise SystemExit("Cannot read which version is running. Nothing was changed.")
    return dict(line.split("\t", 1) for line in listed.splitlines() if "\t" in line)


def code_version() -> str:
    """The branch and commit of this folder, for people."""
    branch = capture(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT)
    commit = capture(["git", "describe", "--always", "--dirty=, with local changes"], cwd=ROOT)
    return f"{branch}, {commit}" if branch and commit else "unknown version"


def build_command(app: str, tag: str, project_id: str, region: str) -> list[str]:
    """The build, its uploaded source code and the image all stay in the region."""
    values = f"_REGION={region},_TAG={tag}"
    if app == "api":
        # Shown on the System page.
        describe = ["git", "describe", "--always", "--dirty", "--abbrev=40", "--exclude=*"]
        values += f",_COMMIT={capture(describe, cwd=ROOT) or ''}"
    return [
        "gcloud",
        "builds",
        "submit",
        f"--config=apps/{app}/cloudbuild.yaml",
        f"--region={region}",
        "--default-buckets-behavior=regional-user-owned-bucket",
        f"--substitutions={values}",
        "--project",
        project_id,
        ".",
    ]


def is_published(app: str, tag: str) -> bool:
    """If the Release workflow published an image of exactly this source code."""
    place = f"{PUBLISHED_IMAGES}/{app}"
    ask = ["curl", "-sf", "--max-time", "20"]
    # Public images also need a token, which everybody gets.
    answer = capture([*ask, f"https://ghcr.io/token?scope=repository:{place}:pull"])
    try:
        token = json.loads(answer or "{}").get("token", "")
    except (json.JSONDecodeError, AttributeError):
        return False
    kinds = "application/vnd.oci.image.manifest.v1+json"
    kinds += ", application/vnd.docker.distribution.manifest.v2+json"
    headers = ["-H", f"Authorization: Bearer {token}", "-H", f"Accept: {kinds}"]
    found = capture([*ask, "-I", *headers, f"https://ghcr.io/v2/{place}/manifests/{tag}"])
    return bool(token) and found is not None


def image_sources(tags: dict, wanted: dict, project_id: str) -> dict[str, str]:
    """Where each image comes from: `there`, `published` or `build`."""

    def source(app: str) -> str:
        if image_exists(wanted[app], project_id):
            return "there"
        return "published" if is_published(app, tags[app]) else "build"

    with console.status("Looking for finished images"), ThreadPoolExecutor() as pool:
        return dict(zip(wanted, pool.map(source, wanted), strict=True))


def show_image_sources(sources: dict[str, str], version: dict | None) -> None:
    name = (version or {}).get("name")
    table = Table.grid(padding=(0, 3))
    for app, source in sources.items():
        text = {
            "there": "already in your project",
            "published": f"copied from published version {name}" if name else "copied from GitHub",
            "build": f"built from this folder, {BUILD_MINUTES[app]} minutes",
        }[source]
        table.add_row(f"[dim]{app}[/]", text)
    console.print("\nImages:")
    console.print(table)


def copy_command(app: str, tag: str, project_id: str, region: str) -> list[str]:
    """Copies a published image inside of Google Cloud, not through this computer."""
    source = f"ghcr.io/{PUBLISHED_IMAGES}/{app}:{tag}"
    target = image_name(app, tag, project_id, region)
    return [
        "gcloud",
        "builds",
        "submit",
        "--no-source",
        "--config=scripts/copy-image.cloudbuild.yaml",
        f"--region={region}",
        f"--substitutions=_SOURCE={source},_TARGET={target}",
        "--project",
        project_id,
    ]


def run_deploy(
    project_id: str, region: str, answers: dict, *, is_running: bool, installed: bool
) -> bool:
    """Plan, ask once, then create everything. Stops at the first step that fails."""
    write_private(LOG_FILE, "")
    init = ["terraform", "init", "-input=false", "-backend-config=backend.hcl", "-reconfigure"]
    if not Step("Prepare Terraform", init, cwd=ENV_DIR).run():
        return False
    try:
        return plan_and_apply(
            project_id, region, answers, is_running=is_running, installed=installed
        )
    finally:
        # The plan describes the whole setup.
        PLAN_FILE.unlink(missing_ok=True)


def plan_and_apply(
    project_id: str, region: str, answers: dict, *, is_running: bool, installed: bool
) -> bool:
    with console.status("Checking what would be created. This takes a minute."):
        tags = {app: source_tag(app) for app in IMAGE_SOURCES}
        version = folder_version()
        # Only new services take their image from here. Existing ones are updated below, after
        # the database.
        images = [
            f"-var=image_tag={tags['api']}",
            f"-var=web_image_tag={tags['web']}",
            f"-var=parse_image_tag={tags['parse']}",
        ]
        plan = make_plan(images)
        wanted = {app: image_name(app, tag, project_id, region) for app, tag in tags.items()}
        services, jobs = {}, {}
        if is_running:
            image = "containers[0].image"
            services = deployed_images(
                "services", f"spec.template.spec.{image}", project_id, region
            )
            jobs = deployed_images(
                "jobs", f"spec.template.spec.template.spec.{image}", project_id, region
            )
        outdated = [
            name
            for name, app in SERVICE_IMAGES.items()
            if name in services and services[name] != wanted[app]
        ]
    if plan is None:
        return False
    show_plan(plan)
    if outdated:
        console.print(f"\nNew version for: [bold]{', '.join(outdated)}[/]\n")
        origin = f"version {version['name']}" if version and version.get("name") else code_version()
        note(f"From this folder: {origin}.")
    if blocked_by_data(plan):
        return False
    changes = plan["create"] or plan["update"] or plan["delete"] or plan["release"] or outdated
    # An installation with a failed database update still has to run it.
    if installed and not changes and jobs.get("migrate") == wanted["api"]:
        if not save_settings(project_id):
            return False
        save_version(project_id, version)
        note("The same images already run, so nothing had to be copied, built or restarted.")
        return True
    # Only before the database exists. Later, the question about its size shows the prices.
    if not is_running or "google_sql_database_instance" in plan["create"]:
        price = estimate(answers)
        console.print(f"\nGoogle Cloud infrastructure: [bold]{price}[/]")
        note(
            "An estimate from US list prices. Google bills it to your project, together with model use. "
            "You can pause the database with `make gcp` or remove everything at any time."
        )
    sources = image_sources(tags, wanted, project_id)
    show_image_sources(sources, version)
    print()
    if plan["delete"]:
        warn(f"{len(plan['delete'])} existing resources would be deleted or replaced:")
        for address in plan["delete"]:
            warn(f"  {address}")
        if prompt("Type delete to allow this", "") != "delete":
            return False
    elif not yes_no(
        "Apply these changes to the running setup?"
        if is_running
        else "Create this in your Google Cloud project?",
        default=False,
    ):
        return False

    if not save_settings(project_id):
        return False
    approved = set(plan["delete"])
    steps: list[Step] = [
        ApplyStep(
            "Check the image registry" if is_running else "Create the image registry",
            approved,
            ["-target=module.artifact_registry", *images],
        )
    ]
    for app in wanted:
        if sources[app] == "there":
            continue
        if sources[app] == "published":
            command = copy_command(app, tags[app], project_id, region)
            steps.append(Step(f"Copy the published {app} image (a few minutes)", command, cwd=ROOT))
            continue
        label = f"Build the {app} image ({BUILD_MINUTES[app]} minutes)"
        steps.append(Step(label, build_command(app, tags[app], project_id, region), cwd=ROOT))
    # Terraform would start it too, but then nobody sees what takes so long.
    if is_running and database_policy(project_id) == "NEVER":
        start = database_command(project_id, start=True)
        steps.append(Step("Start the paused database (about 5 minutes)", start))
    place = ["--region", region, "--project", project_id]
    steps.append(
        ApplyStep(
            "Apply the changes" if is_running else "Create everything else (15 to 20 minutes)",
            approved,
            images,
        )
    )
    # The database first, because new code can need new tables.
    for name, label in (("migrate", "database update"), ("check-model", "model check")):
        if name in jobs and jobs[name] != wanted["api"]:
            command = ["gcloud", "run", "jobs", "update", name, f"--image={wanted['api']}"]
            steps.append(Step(f"Prepare the {label}", [*command, *place]))
    # Only new code can change tables. A database that is created now has nothing to save.
    if (
        is_running
        and "google_sql_database_instance" not in plan["create"]
        and (not installed or jobs.get("migrate") != wanted["api"])
    ):
        steps.append(backup_step(project_id, region, version))
    command = ["gcloud", "run", "jobs", "execute", "migrate", "--wait"]
    steps.append(Step("Update the database", [*command, *place]))
    for name in outdated:
        command = ["gcloud", "run", "services", "update", name]
        image = f"--image={wanted[SERVICE_IMAGES[name]]}"
        steps.append(Step(f"Switch {name} to the new version", [*command, image, *place]))
    how_long = "" if is_running else "The first time takes 30 to 60 minutes. "
    note(f"\n{how_long}Keep this window open. Full log: {LOG_FILE.relative_to(ROOT)}")
    for number, step in enumerate(steps, 1):
        step.label = f"{number} of {len(steps)}  {step.label}"
        if not step.run():
            return False
    save_version(project_id, version)
    remove_old_backups(project_id)
    certificate = "google_compute_managed_ssl_certificate"
    print_address(
        bool(answers.get("app_domain")),
        new_certificate=bool(plan["create"][certificate])
        or any(certificate in address for address in plan["update"]),
    )
    return True


def backup_step(project_id: str, region: str, version: dict | None) -> Step:
    name = f"{BACKUP_NAME} to {short_name(version)}" if version else BACKUP_NAME
    command = ["gcloud", "sql", "backups", "create", "--instance=tride-pg"]
    # Without a location, Google stores it in a wider area than the database.
    command += [f"--location={region}", f"--description={name}", "--project", project_id]
    # `gcloud` alone gives up after ten minutes, and a large database can need longer.
    start_and_wait = (
        'operation=$("$@" --quiet --async --format="value(name)") && '
        'gcloud sql operations wait "$operation" --timeout=unlimited --project "$0" --quiet'
    )
    return Step("Back up the database", ["/bin/sh", "-c", start_and_wait, project_id, *command])


def remove_old_backups(project_id: str) -> None:
    """Keeps the newest backups of this setup. Never touches daily ones or somebody's own."""
    place = ["--instance=tride-pg", "--project", project_id, "--quiet"]
    with console.status("Removing old backups"):
        listed = capture(["gcloud", "sql", "backups", "list", "--format=json", *place])
        ours = [
            backup
            for backup in json.loads(listed or "[]")
            if backup.get("type") == "ON_DEMAND"
            and backup.get("status") == "SUCCESSFUL"
            and str(backup.get("description", "")).startswith(BACKUP_NAME)
        ]
        ours.sort(key=lambda backup: backup["windowStartTime"], reverse=True)
        results = [
            capture(["gcloud", "sql", "backups", "delete", str(backup["id"]), *place])
            for backup in ours[KEPT_BACKUPS:]
        ]
    if listed is None or None in results:
        warn("Old backups could not be removed. The next update tries again.")


def make_plan(options: list[str] | None = None) -> dict | None:
    """Writes the plan file and returns what it would change."""
    # Owner-only before Terraform writes to it.
    write_private(PLAN_FILE, "")
    command = ["terraform", "plan", "-input=false", "-no-color", f"-out={PLAN_FILE.name}"]
    result = subprocess.run(
        [*command, *(options or [])],
        cwd=ENV_DIR,
        check=False,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    if result.returncode != 0:
        warn(result.stderr)
        warn("Terraform could not make a plan.")
        return None
    shown = capture(["terraform", "show", "-json", PLAN_FILE.name], cwd=ENV_DIR)
    if shown is None:
        warn("Terraform could not show the plan.")
        return None
    changes = [
        change
        for change in json.loads(shown).get("resource_changes", [])
        if change.get("mode") == "managed"
    ]
    created = Counter(c["type"] for c in changes if c["change"]["actions"] == ["create"])
    replaced = [
        c["address"]
        for c in changes
        if c["change"]["actions"] == ["create", "delete"] and c["type"] in REPLACEABLE_TYPES
    ]
    updated = [c["address"] for c in changes if c["change"]["actions"] == ["update"]] + replaced
    # Terraform stops managing these, and nothing happens to them.
    released = [c["address"] for c in changes if c["change"]["actions"] == ["forget"]]
    deleted = [
        c["address"]
        for c in changes
        if "delete" in c["change"]["actions"]
        and c["address"] not in replaced
        and c["type"] not in HARMLESS_DELETES
    ]
    lost = [
        c["address"]
        for c in changes
        if "delete" in c["change"]["actions"] and c["type"] in KEPT_TYPES
    ]
    return {
        "create": created,
        "update": updated,
        "delete": deleted,
        "data": lost,
        "release": released,
    }


def blocked_by_data(plan: dict) -> bool:
    if not plan["data"]:
        return False
    warn("\nStopped. This would delete or replace a part that holds your data:")
    for address in plan["data"]:
        warn(f"  {address}")
    print("This script never does that. Nothing was changed in the cloud.")
    return True


def show_plan(plan: dict) -> None:
    created, updated, deleted = plan["create"], plan["update"], plan["delete"]
    total = sum(created.values())
    if not total and not updated and not deleted and not plan["release"]:
        print("\nNo infrastructure changes.")
        return
    paid = {
        "google_sql_database_instance": "PostgreSQL database",
        "google_compute_global_forwarding_rule": "Load balancer addresses",
        "google_compute_security_policy": "Request limits (Cloud Armor)",
        "google_cloud_run_v2_service": "Services (Cloud Run)",
        "google_storage_bucket": "File storage",
    }
    console.print("\n[bold]Infrastructure changes[/]")
    print(f"New: {total}, changed: {len(updated)}, deleted: {len(deleted)}\n")
    if plan["release"]:
        note("Terraform no longer stores your secrets. They stay in Secret Manager as they are.\n")
    if total:
        table = Table.grid(padding=(0, 2))
        table.add_column(justify="right")
        for kind, name in paid.items():
            if created[kind]:
                table.add_row(f"  {created[kind]}", name)
        free = sum(count for kind, count in created.items() if kind not in paid)
        if free:
            table.add_row(f"  {free}", "Networks, permissions, secrets and other settings")
        console.print(table)
    for address in updated:
        print(f"  Changed: {address}")


def image_exists(image: str, project_id: str) -> bool:
    command = ["gcloud", "artifacts", "docker", "images", "describe", image]
    return capture([*command, "--project", project_id]) is not None


def print_address(own_domain: bool, *, new_certificate: bool) -> None:
    url = capture(["terraform", "output", "-raw", "app_url"], cwd=ENV_DIR)
    if url:
        print(f"\nAddress: {url}")
        print(f"For agents: {url}/mcp")
    address = capture(["terraform", "output", "-raw", "lb_ip"], cwd=ENV_DIR)
    if not new_certificate:
        return
    if own_domain and address:
        print(f"Add a DNS record of type A for your domain with the value {address}.")
    print("The certificate can take up to an hour. Until then the browser shows an error.")


def print_post_deploy(admin_email: str) -> None:
    print(f"\nOpen the address and sign in with Google as {admin_email or 'the first person'}.")
    print("That account becomes the admin. No separate password is needed.")
    print("Run make gcp again to install new code, or to pause the database and save money.")


def model_name(answers: dict) -> str:
    if answers.get("use_private_inference"):
        return "private model servers"
    return str(answers.get("base_model") or next(iter(MODELS["base_model"])))


def print_summary(answers: dict) -> None:
    people = [member.removeprefix("user:") for member in answers["iap_allowed_members"]]
    groups = {
        "Google Cloud": {
            "Project": answers["project_id"],
            "Region": answers["region"],
            "Address": answers.get("app_domain") or "free nip.io address",
        },
        "Database": {
            "Size": size_name(answers),
            "Data protection": "on" if answers.get("deletion_protection", True) else "off",
        },
        "Access": {
            "Sign-in": "Google (IAP)",
            "People": ", ".join(people),
            "Admin": answers.get("bootstrap_admin_email") or "first person who signs in",
        },
        "Model": {"Language model": model_name(answers)},
    }
    if answers.get("alert_email"):
        groups["Access"]["Alert email"] = answers["alert_email"]
    table = Table.grid(padding=(0, 3))
    for number, (group, rows) in enumerate(groups.items()):
        if number:
            table.add_row()
        table.add_row(f"[bold]{group}[/]")
        for name, value in rows.items():
            table.add_row(f"  [dim]{name}[/]", escape(str(value)))
    console.print()
    console.print(
        Panel(table, title="Your setup", title_align="left", expand=False, padding=(1, 2))
    )


def chosen_size(answers: dict) -> dict | None:
    """The size with these database settings, or None for a database of someone's own choice."""
    settings = {
        "database_tier": answers.get("database_tier", "db-custom-2-8192"),
        "database_high_availability": bool(answers.get("database_high_availability", False)),
    }
    return next((size for size in SIZES if size["settings"] == settings), None)


def size_name(answers: dict) -> str:
    tier = answers.get("database_tier", "db-custom-2-8192")
    if size := chosen_size(answers):
        return f"{size['name']} ({tier})"
    return f"{tier}{' + HA' if answers.get('database_high_availability') else ''}"


def estimate(answers: dict) -> str:
    if answers.get("use_private_inference"):
        return "unknown, because GPU servers cost much more"
    size = chosen_size(answers)
    return f"about {monthly_price(size)} USD a month" if size else "unknown for this database size"


# --- Terminal ---


console = Console(highlight=False)
# Longer lines are hard to read.
TEXT_WIDTH = 90
# An empty line between a question and its list, in place of the hint about keys.
GAP = "\n"


class Step:
    """A long command, shown as one line with its latest output and the time."""

    def __init__(self, label: str, command: list[str], *, cwd: Path | None = None) -> None:
        self.label = label
        self.command = command
        self.cwd = cwd
        self.total: int | None = None

    def run(self) -> bool:
        errors: list[str] = []
        recent: deque[str] = deque(maxlen=15)
        done: set[str] = set()
        columns = (
            SpinnerColumn(),
            TextColumn("[bold]{task.description}[/]"),
            BarColumn(bar_width=20),
            TimeElapsedColumn(),
            TextColumn("{task.fields[detail]}", style="dim"),
        )
        with Progress(*columns, console=console, transient=True) as progress:
            task = progress.add_task(escape(self.label), total=None, detail="")
            with LOG_FILE.open("a", encoding="utf-8") as log:
                log.write(f"\n=== {self.label}\n+ {' '.join(self.command)}\n")
                process = subprocess.Popen(
                    self.command,
                    cwd=self.cwd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                )
                assert process.stdout is not None
                try:
                    for line in process.stdout:
                        log.write(line)
                        log.flush()
                        event = terraform_event(line)
                        detail = str(event.get("@message", "")) if event else line.strip()
                        if not detail:
                            continue
                        recent.append(detail)
                        address = event.get("hook", {}).get("resource", {})
                        if event.get("type") == "apply_complete":
                            done.add(address.get("addr", ""))
                        elif event.get("type") == "diagnostic" and event["@level"] == "error":
                            errors.append(f"{detail}\n{event['diagnostic'].get('detail', '')}")
                        # One line at any window width.
                        room = max(10, console.width - len(self.label) - 40)
                        progress.update(
                            task,
                            detail=escape(detail[:room]),
                            total=self.total,
                            completed=len(done),
                        )
                    code = process.wait()
                except KeyboardInterrupt:
                    # The command got Ctrl+C too. Terraform needs time to save its state.
                    progress.update(task, detail="Stopping safely. Please wait.")
                    process.wait()
                    raise
            seconds = int(progress.tasks[0].elapsed or 0)
        if code == 0:
            console.print(
                f"[green]✓[/] {escape(self.label)}  [dim]{seconds // 60}:{seconds % 60:02}[/]"
            )
            return True
        console.print(f"[red]✗ Failed: {escape(self.label)}[/]")
        warn("\n".join(errors or recent))
        note(f"Full log: {LOG_FILE.relative_to(ROOT)}")
        return False


class ApplyStep(Step):
    """Applies a fresh plan, and only if it deletes nothing that was not approved."""

    def __init__(self, label: str, approved: set[str], options: list[str] | None = None) -> None:
        command = ["terraform", "apply", "-input=false", "-json", PLAN_FILE.name]
        super().__init__(label, command, cwd=ENV_DIR)
        self.approved = approved
        self.options = options

    def run(self) -> bool:
        with console.status(escape(self.label)):
            plan = make_plan(self.options)
        if plan is None or blocked_by_data(plan):
            return False
        if surprise := set(plan["delete"]) - self.approved:
            warn("Stopped. Something changed since you approved the list. This would be deleted:")
            warn("\n".join(sorted(surprise)))
            return False
        self.total = sum(plan["create"].values()) + len(plan["update"]) or None
        return super().run()


def terraform_event(line: str) -> dict:
    """An event of `terraform apply -json`, or empty for any other output."""
    if not line.startswith("{"):
        return {}
    try:
        event = json.loads(line)
    except ValueError:
        return {}
    return event if isinstance(event, dict) and "@message" in event else {}


def explain(text: str, facts: dict[str, str] | None = None) -> None:
    """What a step is about, with room around it."""
    if text:
        console.print(escape(f"\n{text}"), width=min(TEXT_WIDTH, console.width))
    if facts:
        table = Table.grid(padding=(0, 3, 1, 0))
        table.add_column(style="bold", no_wrap=True)
        table.add_column(overflow="fold")
        for name, fact in facts.items():
            table.add_row(name, escape(fact))
        console.print()
        console.print(table, width=min(TEXT_WIDTH, console.width))
    console.print()


def note(text: str) -> None:
    console.print(escape(text), style="dim")


def warn(text: str) -> None:
    console.print(escape(text), style="red")


def run(command: list[str], *, check: bool = False) -> bool:
    note("+ " + " ".join(command))
    result = subprocess.run(command, check=False)
    if check and result.returncode != 0:
        raise SystemExit(result.returncode)
    return result.returncode == 0


def capture(command: list[str], *, cwd: Path | None = None) -> str | None:
    """The output, or None if the command failed or does not exist."""
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            check=False,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def title(number: int | None, name: str) -> None:
    step = f"{number} of 7  " if number else ""
    console.print("\n")
    console.rule(f"[bold]{step}{name}[/]", align="left")


can_go_back = False


@contextmanager
def esc_goes_back() -> Iterator[None]:
    """Inside of this, Esc in any question raises `GoBack`."""
    global can_go_back
    before, can_go_back = can_go_back, True
    try:
        yield
    finally:
        can_go_back = before


def ask(question: questionary.Question) -> Any:
    if can_go_back:
        keys = KeyBindings()

        @keys.add("escape", eager=True)
        def _(event) -> None:
            event.app.exit(exception=GoBack())

        app = question.application
        app.key_bindings = merge_key_bindings([app.key_bindings or KeyBindings(), keys])
    return question.unsafe_ask()


def choose(label: str, options: list[str], default: int) -> int:
    """Arrow keys or the number, then Enter. The first screen explains the keys."""
    choices = [questionary.Choice(option, value=i) for i, option in enumerate(options)]
    return ask(
        questionary.select(
            label,
            choices=choices,
            default=choices[default],
            use_shortcuts=len(options) <= 9,
            instruction=GAP,
        )
    )


def prompt(label: str, default: str) -> str:
    end = "" if label.endswith("?") else ":"
    return ask(questionary.text(f"{label}{end}", default=default)).strip()


def prompt_required(label: str, default: str = "") -> str:
    return ask_valid(label, default, r".+", "An answer is required.")


def ask_valid(label: str, default: str, pattern: str, hint: str) -> str:
    def check(value: str) -> bool | str:
        return bool(re.fullmatch(pattern, value.strip())) or hint

    return ask(questionary.text(f"{label}:", default=default, validate=check)).strip()


def ask_secret(answers: dict, label: str, setting: str) -> None:
    """Without an answer, the saved one stays."""
    saved = has_secret(answers, setting)

    def check(value: str) -> bool | str:
        return bool(value.strip()) or saved or "An answer is required."

    suffix = ", Enter keeps the saved one" if saved else ""
    typed = ask(questionary.password(f"{label}{suffix}:", validate=check)).strip()
    if typed:
        answers[setting] = typed


def yes_no(label: str, *, default: bool) -> bool:
    return ask(questionary.confirm(label, default=default))


if __name__ == "__main__":
    try:
        raise SystemExit(main(*sys.argv[1:2]))
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Your answers are saved. Run `make gcp` to continue.", file=sys.stderr)
        raise SystemExit(130)
