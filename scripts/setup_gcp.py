"""Guided Google Cloud setup: asks, writes the Terraform settings, shows the plan, applies it.

Run it again at any time. Saved answers are the defaults, and finished steps are kept.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter, deque
from pathlib import Path

import questionary
from rich.box import SIMPLE_HEAVY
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
# Answers of an unfinished run, including client secrets. Gitignored, owner only.
CACHE_FILE = ENV_DIR / ".setup_gcp_cache.json"

DEFAULT_GEMINI_LLM_MODEL = "gemini-4-hydrogen"
RETIRED_MODELS = {"gemini-2.5-flash"}
BILLING_LIMIT_URL = "https://support.google.com/code/contact/billing_quota_increase"

REGIONS = [
    ("europe-west1", "Belgium, EU"),
    ("europe-west4", "Netherlands, EU"),
    ("europe-west3", "Frankfurt, EU"),
    ("us-central1", "Iowa, US"),
]

# Estimated USD a month without use: US list prices, 730 hours, model use excluded.
DISK_PRICE = 3
ENTRY_PRICE = 25  # Load balancer and request limits.

SIZES = [
    {
        "name": "Trial",
        "settings": {"database_tier": "db-g1-small", "database_high_availability": False},
        "database_price": 26,
        "best_for": "Trying Tride for a short time",
        "machine": "Shared CPU, 1.7 GB memory",
        "outage": "Offline until Google repairs it or you restore a backup",
        "promise": "None",
    },
    {
        "name": "Team",
        "settings": {"database_tier": "db-custom-2-8192", "database_high_availability": False},
        "database_price": 101,
        "best_for": "Daily work of a team",
        "machine": "2 own CPUs, 8 GB memory",
        "outage": "Offline until Google repairs it or you restore a backup",
        "promise": "None",
    },
    {
        "name": "Team with a standby",
        "settings": {"database_tier": "db-custom-2-8192", "database_high_availability": True},
        "database_price": 202,
        "disk_price": 7,
        "best_for": "Teams that cannot wait for a repair",
        "machine": "2 own CPUs, 8 GB memory, twice",
        "outage": "The standby takes over in about a minute",
        "promise": "Covered by Google's agreement",
    },
]

OPENAI_DEFAULTS = {
    "cloud_openai_base_url": "https://api.openai.com/v1",
    "cloud_openai_llm_model": "gpt-4o-mini",
    "cloud_openai_embed_model": "text-embedding-3-small",
    "cloud_openai_embedding_dim": 1536,
    "cloud_openai_llm_auth_mode": "static",
    "cloud_openai_embed_auth_mode": "static",
}

REQUIRED = (
    "project_id",
    "region",
    "iap_oauth_client_id",
    "iap_oauth_client_secret",
    "iap_allowed_members",
)


def main() -> int:
    console.print(
        Panel(
            "Answer a few questions, check the plan, and Tride is set up for you.\n"
            "Nothing that costs money is created before you say yes.\n"
            "Ctrl+C stops at any time. Your answers are saved.",
            title="Tride on Google Cloud",
            title_align="left",
            expand=False,
        )
    )

    answers = load_existing()
    with console.status("Checking the tools and your login"):
        missing = missing_logins()
    log_in(missing)
    if all(answers.get(key) for key in REQUIRED):
        print(f"\nSaved settings: {answers['project_id']} in {answers['region']}")
        if choose("What now?", ["Continue with the saved settings", "Change the settings"], 0) == 1:
            ask_everything(answers)
        else:
            ensure_project(answers["project_id"])
    else:
        ask_everything(answers)

    write_backend(answers["project_id"])
    write_tfvars(answers)
    CACHE_FILE.unlink(missing_ok=True)
    print_summary(answers)
    print(f"\nSaved in {TFVARS_FILE.relative_to(ROOT)}")
    if not yes_no("Prepare the project and show what would be created?", default=True):
        print("Stopped. Run `make gcp` to continue.")
        return 0

    ensure_bootstrap_apis(answers["project_id"])
    ensure_state_bucket(answers["project_id"], answers["region"])
    if not run_deploy(answers["project_id"], answers["region"], answers):
        print("\nNot finished. Run `make gcp` to continue. Finished steps are kept.")
        return 1
    print_post_deploy(str(answers.get("bootstrap_admin_email", "")))
    return 0


# --- Questions ---


def ask_everything(answers: dict) -> None:
    title(1, "Project")
    answers["project_id"] = ask_project(str(answers.get("project_id", "")))
    save_cache(answers)

    title(2, "Region")
    print("The database, files, backups and logs stay in this region.")
    print("With an EU region, Gemini also runs in the EU.")
    answers["region"] = ask_region(str(answers.get("region", "")))
    save_cache(answers)

    title(3, "Size")
    answers.update(ask_size(answers))
    save_cache(answers)

    title(4, "Address")
    print("Leave empty for a free address like tride-1-2-3-4.nip.io.")
    print("With your own domain, you add a DNS record at the end.")
    answers["app_domain"] = ask_domain(str(answers.get("app_domain", "")))
    save_cache(answers)

    title(5, "Google sign-in")
    ask_iap_client(answers)
    save_cache(answers)

    title(6, "People")
    ask_people(answers)
    save_cache(answers)

    title(7, "Google Drive")
    ask_drive(answers)
    save_cache(answers)

    title(8, "Model")
    ask_model(answers)
    save_cache(answers)


def ask_project(saved: str) -> str:
    with console.status("Loading your projects"):
        listed = capture(["gcloud", "projects", "list", "--format=json(projectId,name)"])
    projects = [(p["projectId"], p.get("name", "")) for p in json.loads(listed or "[]")]
    ids = [project_id for project_id, _ in projects]
    options = [f"{project_id} ({name})" for project_id, name in projects]
    default = ids.index(saved) if saved in ids else len(options)
    picked = choose("Project", [*options, "Create a new project"], default)
    if picked < len(ids):
        project_id = ids[picked]
    else:
        project_id = ask_valid(
            "ID for the new project. It cannot be changed later",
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
    print("This project has no billing yet.")
    names = [account["displayName"] for account in accounts]
    picked = choose("Billing account to connect", [*names, "Stop"], 0)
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
    options = [f"{region} ({place})" for region, place in REGIONS]
    default = names.index(saved) if saved in names else (len(names) if saved else 0)
    picked = choose("Region", [*options, "Another region"], default)
    region = (
        names[picked]
        if picked < len(names)
        else ask_valid("Region", saved, r"[a-z]+-[a-z]+\d+", "Use a name like europe-west1.")
    )
    if saved and region != saved:
        print(f"The saved region was {saved}. Data in an existing setup does not move with it.")
    return region


def monthly_price(size: dict) -> int:
    """Rounded to 5, because it is only an estimate."""
    exact = size["database_price"] + size.get("disk_price", DISK_PRICE) + ENTRY_PRICE
    return 5 * round(exact / 5)


def size_table() -> Table:
    table = Table(title="Compare the sizes", title_justify="left", box=SIMPLE_HEAVY)
    table.add_column("")
    for size in SIZES:
        table.add_column(size["name"], overflow="fold")
    rows = [
        ("Best for", [size["best_for"] for size in SIZES]),
        ("Database", [size["machine"] for size in SIZES]),
        ("If its zone fails", [size["outage"] for size in SIZES]),
        ("Uptime agreement", [size["promise"] for size in SIZES]),
        ("Database price", [f"{size['database_price']} USD" for size in SIZES]),
        ("Disk, 20 GB", [f"{size.get('disk_price', DISK_PRICE)} USD" for size in SIZES]),
        ("Load balancer, limits", [f"{ENTRY_PRICE} USD"] * len(SIZES)),
        ("Total a month", [f"[bold]about {monthly_price(size)} USD[/]" for size in SIZES]),
    ]
    for name, cells in rows:
        table.add_row(f"[bold]{name}[/]", *cells)
    return table


def ask_size(answers: dict) -> dict:
    console.print(size_table())
    note("The same in every size: daily backups kept for 7 days, restore to any moment in")
    note("that time, and a disk that grows by itself. You can change the size later.")
    note("Not included: model use, stored files, and servers while they answer requests.")
    note("`make pause` stops the database. Then about 30 USD a month remain.")
    options = [f"{size['name']}, about {monthly_price(size)} USD a month" for size in SIZES]
    current = {key: answers.get(key) for key in SIZES[0]["settings"]}
    saved = next((i for i, size in enumerate(SIZES) if size["settings"] == current), None)
    custom = bool(answers.get("database_tier")) and saved is None
    if custom:
        options.append(f"Keep {answers['database_tier']}")
    picked = choose("Size", options, len(SIZES) if custom else (1 if saved is None else saved))
    size = dict(SIZES[picked]["settings"]) if picked < len(SIZES) else {}
    note("Protection stops `terraform destroy` from deleting the database and files.")
    size["deletion_protection"] = yes_no(
        "Protect the data?", default=bool(answers.get("deletion_protection", picked != 0))
    )
    return size


def ask_domain(saved: str) -> str:
    while True:
        value = prompt("Domain", saved)
        if not value:
            return ""
        if re.fullmatch(r"([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}", value):
            return value
        print("Enter only the name, like tride.example.com.")


def ask_iap_client(answers: dict) -> None:
    project_id = answers["project_id"]
    base = "https://console.cloud.google.com/auth"
    print("Only people you allow can open Tride. Google needs a login client for this,")
    print("and it can only be made by hand:")
    print(f"  1. Name the app and choose the audience: {base}/branding?project={project_id}")
    print("     Internal is for your organization only. With External, also add")
    print(f"     each person as a test user: {base}/audience?project={project_id}")
    print(f"  2. Create a client of type Web application: {base}/clients?project={project_id}")
    print("If the project is missing in the console, check the Google account or reload.")
    print()
    client_id = ask_valid(
        "Client ID",
        str(answers.get("iap_oauth_client_id", "")),
        r"[\w-]+\.apps\.googleusercontent\.com",
        "It ends with .apps.googleusercontent.com.",
    )
    answers["iap_oauth_client_id"] = client_id
    print("\n  3. Add this under Authorized redirect URIs of the client, and save:")
    print(f"     https://iap.googleapis.com/v1/oauth/clientIds/{client_id}:handleRedirect\n")
    answers["iap_oauth_client_secret"] = secret(
        "Client secret", str(answers.get("iap_oauth_client_secret", ""))
    )


def ask_people(answers: dict) -> None:
    me = capture(["gcloud", "config", "get-value", "account"]) or ""
    print("Emails or whole domains that may open Tride, separated by commas.")
    print("For example: anna@example.com, domain:example.com, group:team@example.com")
    default = ", ".join(answers.get("iap_allowed_members") or [me])
    while True:
        members = [to_member(item) for item in prompt("People", default).split(",") if item.strip()]
        if members and all(members):
            break
        print("Use emails, domain:NAME or group:EMAIL.")
    answers["iap_allowed_members"] = members
    print("\nThe admin registers first. Nobody else can take that place.")
    answers["bootstrap_admin_email"] = ask_valid(
        "Admin email",
        str(answers.get("bootstrap_admin_email") or me),
        r"[^@\s\"]+@[^@\s\"]+\.[^@\s\"]+",
        "Enter an email address.",
    )


def to_member(text: str) -> str:
    """An IAM member, or an empty string if the text is not one."""
    text = text.strip()
    if re.fullmatch(r"(user|group|serviceAccount):[^@\s\"]+@[^@\s\"]+", text):
        return text
    if re.fullmatch(r"domain:[\w.-]+\.\w+", text):
        return text
    return f"user:{text}" if re.fullmatch(r"[^@:\s\"]+@[^@\s\"]+\.[^@\s\"]+", text) else ""


def ask_drive(answers: dict) -> None:
    if not yes_no("Connect Google Drive now?", default=bool(answers.get("google_drive_client_id"))):
        answers.update(google_drive_client_id="", google_drive_client_secret="")
        print("You can add it later with `make gcp`.")
        return
    print("Create a second client of type Web application for Drive, with this redirect URI:")
    domain = answers.get("app_domain") or "YOUR_ADDRESS"
    print(f"  https://{domain}/v1/connectors/google-drive/callback")
    if domain == "YOUR_ADDRESS":
        print("The address is shown at the end. Add the redirect URI then.")
    answers["google_drive_client_id"] = prompt_required(
        "Drive client ID", str(answers.get("google_drive_client_id", ""))
    )
    answers["google_drive_client_secret"] = secret(
        "Drive client secret",
        str(answers.get("google_drive_client_secret", "")),
    )


def ask_model(answers: dict) -> None:
    saved = answers.get("cloud_gemini_llm_model", "")
    answers["cloud_gemini_llm_model"] = (
        DEFAULT_GEMINI_LLM_MODEL if not saved or saved in RETIRED_MODELS else saved
    )
    answers.setdefault("cloud_gemini_embed_model", "gemini-embedding-001")
    if answers.get("use_private_inference"):
        print("Keeping the private model servers from your settings.")
        return
    providers = ["gemini", "openai_compat"]
    current = answers.get("cloud_model_provider", "gemini")
    picked = choose(
        "Model",
        [
            f"Gemini on Google Cloud ({answers['cloud_gemini_llm_model']}), no API key needed",
            "Another service with an OpenAI-compatible API",
        ],
        providers.index(current) if current in providers else 0,
    )
    answers["cloud_model_provider"] = providers[picked]
    if picked == 0:
        return
    for key, value in OPENAI_DEFAULTS.items():
        answers.setdefault(key, value)
    if str(answers["region"]).startswith("europe-"):
        print(
            "Document text goes to this service. Check where it runs if data must stay in the EU."
        )
    for key, label in (
        ("cloud_openai_base_url", "Base URL"),
        ("cloud_openai_llm_model", "Language model"),
        ("cloud_openai_embed_model", "Embedding model"),
    ):
        answers[key] = prompt_required(label, str(answers[key]))
    answers["cloud_openai_embedding_dim"] = int(
        ask_valid(
            "Embedding size",
            str(answers["cloud_openai_embedding_dim"]),
            r"[1-9]\d*",
            "Enter a whole number.",
        )
    )
    answers["cloud_openai_api_key"] = secret(
        "API key", str(answers.get("cloud_openai_api_key", ""))
    )
    print("Separate services for chat and embeddings: see terraform.tfvars.example.")


# --- Saving ---


def load_existing() -> dict:
    values: dict = {}
    if TFVARS_FILE.exists():
        values.update(parse_tfvars(TFVARS_FILE.read_text(encoding="utf-8")))
    # Only from an unfinished run. Older versions of this script left the file behind.
    if CACHE_FILE.exists() and (
        not TFVARS_FILE.exists() or CACHE_FILE.stat().st_mtime > TFVARS_FILE.stat().st_mtime
    ):
        try:
            cached = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            cached = None
        if isinstance(cached, dict):
            values.update(cached)
    return values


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
    lines = ["# Written by `make gcp`. Your own changes are kept."]
    lines += [f"{key} = {hcl(value)}" for key, value in answers.items() if key in known]
    write_private(TFVARS_FILE, "\n".join(lines) + "\n")


def write_backend(project_id: str) -> None:
    BACKEND_FILE.write_text(
        f'bucket = "{project_id}-terraform-state"\nprefix = "dev"\n', encoding="utf-8"
    )


def save_cache(answers: dict) -> None:
    write_private(CACHE_FILE, json.dumps(answers, indent=2) + "\n")


def write_private(path: Path, text: str) -> None:
    """These files hold secrets, so only the owner may read them, from the first byte."""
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
    """Terraform needs these before it can turn on the others."""
    services = ["cloudresourcemanager", "serviceusage", "iam", "storage"]
    names = [f"{service}.googleapis.com" for service in services]
    run(["gcloud", "services", "enable", *names, "--project", project_id], check=True)


def ensure_state_bucket(project_id: str, region: str) -> None:
    bucket = f"gs://{project_id}-terraform-state"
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


def build_command(app: str, project_id: str, region: str) -> list[str]:
    """The build, its uploaded source code and the image all stay in the region."""
    return [
        "gcloud",
        "builds",
        "submit",
        f"--config=apps/{app}/cloudbuild.yaml",
        f"--region={region}",
        "--default-buckets-behavior=regional-user-owned-bucket",
        f"--substitutions=_REGION={region}",
        "--project",
        project_id,
        ".",
    ]


def run_deploy(project_id: str, region: str, answers: dict) -> bool:
    """Plan, ask once, then create everything. Stops at the first step that fails."""
    write_private(LOG_FILE, "")
    init = ["terraform", "init", "-input=false", "-backend-config=backend.hcl", "-reconfigure"]
    if not Step("Prepare Terraform", init, cwd=ENV_DIR).run():
        return False
    plan = show_plan()
    if plan is None:
        return False
    price = estimate(answers)
    console.print(f"\nEstimated price without use: [bold]{price}[/]")
    note(
        "Model use and larger storage are extra. Prices are US list prices, your region can differ."
    )
    if plan["delete"]:
        print(f"\nWARNING: {len(plan['delete'])} existing resources would be deleted or replaced:")
        for address in plan["delete"]:
            print(f"  {address}")
        if prompt("Type delete to allow this", "") != "delete":
            return False
    elif not yes_no("Create this now? It starts to cost money", default=False):
        return False

    apply = ["terraform", "apply", "-input=false", "-auto-approve", "-json"]
    steps = [
        Step("Create the image registry", [*apply, "-target=module.artifact_registry"], cwd=ENV_DIR)
    ]
    for app, minutes in (("api", "5 to 10"), ("web", "2 to 5"), ("parse", "10 to 15")):
        if image_exists(app, project_id, region):
            note(f"The {app} image already exists, so it is not built again.")
            continue
        label = f"Build the {app} image ({minutes} minutes)"
        steps.append(Step(label, build_command(app, project_id, region), cwd=ROOT))
    steps += [
        Step("Create everything else (15 to 20 minutes)", apply, cwd=ENV_DIR),
        Step(
            "Prepare the database",
            ["gcloud", "run", "jobs", "execute", "migrate"]
            + ["--region", region, "--wait", "--project", project_id],
        ),
    ]
    note(
        f"\nThis takes 30 to 60 minutes. Keep this window open. Full log: {LOG_FILE.relative_to(ROOT)}"
    )
    for number, step in enumerate(steps, 1):
        step.label = f"{number} of {len(steps)}  {step.label}"
        if not step.run():
            return False
    print_address(bool(answers.get("app_domain")))
    return True


def show_plan() -> dict | None:
    """What Terraform would change. The plan file holds secrets, so it is deleted."""
    try:
        # Owner-only before Terraform writes to it.
        write_private(PLAN_FILE, "")
        command = ["terraform", "plan", "-input=false", "-no-color", f"-out={PLAN_FILE.name}"]
        with console.status("Checking what would be created. This takes a minute."):
            result = subprocess.run(
                command,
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
    finally:
        PLAN_FILE.unlink(missing_ok=True)
    if shown is None:
        print("!! Terraform could not show the plan.")
        return None
    changes = [
        change
        for change in json.loads(shown).get("resource_changes", [])
        if change.get("mode") == "managed"
    ]
    created = Counter(c["type"] for c in changes if c["change"]["actions"] == ["create"])
    updated = [c["address"] for c in changes if c["change"]["actions"] == ["update"]]
    deleted = [c["address"] for c in changes if "delete" in c["change"]["actions"]]
    paid = {
        "google_sql_database_instance": "PostgreSQL database",
        "google_compute_global_forwarding_rule": "Load balancer addresses",
        "google_compute_security_policy": "Request limits (Cloud Armor)",
        "google_cloud_run_v2_service": "Services (Cloud Run)",
        "google_storage_bucket": "File storage",
    }
    table = Table(title="What Terraform would do", title_justify="left")
    table.add_column("Count", justify="right")
    table.add_column("What")
    for kind, name in paid.items():
        if created[kind]:
            table.add_row(str(created[kind]), name)
    free = sum(count for kind, count in created.items() if kind not in paid)
    if free:
        table.add_row(str(free), "Networks, permissions, secrets and other settings")
    for address in updated:
        table.add_row("", f"changed: {escape(address)}")
    table.caption = (
        f"New: {sum(created.values())}, changed: {len(updated)}, deleted: {len(deleted)}"
    )
    console.print(table)
    return {"create": created, "update": updated, "delete": deleted}


def image_exists(app: str, project_id: str, region: str) -> bool:
    image = f"{region}-docker.pkg.dev/{project_id}/tride/{app}:latest"
    command = ["gcloud", "artifacts", "docker", "images", "describe", image]
    return capture([*command, "--project", project_id]) is not None


def print_address(own_domain: bool) -> None:
    url = capture(["terraform", "output", "-raw", "app_url"], cwd=ENV_DIR)
    if url:
        print(f"\nAddress: {url}")
        print(f"For agents: {url}/mcp")
    address = capture(["terraform", "output", "-raw", "lb_ip"], cwd=ENV_DIR)
    if own_domain and address:
        print(f"Add a DNS record of type A for your domain with the value {address}.")
    print("The certificate can take up to an hour. Until then the browser shows an error.")


def print_post_deploy(admin_email: str) -> None:
    print(f"\nOpen the address and register as {admin_email or 'the first person'}.")
    print("That account becomes the admin.")
    print("New code later: make deploy. Stop the database to save money: make pause.")


def print_summary(answers: dict) -> None:
    model = (
        "private model servers"
        if answers.get("use_private_inference")
        else answers.get("cloud_openai_llm_model")
        if answers.get("cloud_model_provider") == "openai_compat"
        else answers.get("cloud_gemini_llm_model")
    )
    rows = [
        ("Project", answers["project_id"]),
        ("Region", answers["region"]),
        ("Database", answers.get("database_tier", "db-custom-2-8192")),
        ("Standby", "yes" if answers.get("database_high_availability") else "no"),
        ("Data protected", "yes" if answers.get("deletion_protection", True) else "no"),
        ("Address", answers.get("app_domain") or "free nip.io address"),
        ("People", ", ".join(answers["iap_allowed_members"])),
        ("Admin", answers.get("bootstrap_admin_email") or "first person"),
        ("Google Drive", "yes" if answers.get("google_drive_client_id") else "no"),
        ("Model", model),
        ("Price without use", estimate(answers)),
    ]
    table = Table.grid(padding=(0, 3))
    for name, value in rows:
        table.add_row(f"[bold]{name}[/]", escape(str(value)))
    console.print()
    console.print(Panel(table, title="Your setup", title_align="left", expand=False))


def estimate(answers: dict) -> str:
    if answers.get("use_private_inference"):
        return "unknown, because GPU servers cost much more"
    tier = answers.get("database_tier", "db-custom-2-8192")
    standby = bool(answers.get("database_high_availability", False))
    for size in SIZES:
        if size["settings"] == {"database_tier": tier, "database_high_availability": standby}:
            return f"about {monthly_price(size)} USD a month"
    return "unknown for this database size"


# --- Terminal ---


console = Console(highlight=False)


class Step:
    """A long command, shown as one line with its latest output and the time."""

    def __init__(self, label: str, command: list[str], *, cwd: Path | None = None) -> None:
        self.label = label
        self.command = command
        self.cwd = cwd

    def run(self) -> bool:
        errors: list[str] = []
        recent: deque[str] = deque(maxlen=15)
        planned: set[str] = set()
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
                        address = event.get("change", event.get("hook", {})).get("resource", {})
                        if event.get("type") == "planned_change":
                            planned.add(address.get("addr", ""))
                        elif event.get("type") == "apply_complete":
                            done.add(address.get("addr", ""))
                        elif event.get("type") == "diagnostic" and event["@level"] == "error":
                            errors.append(f"{detail}\n{event['diagnostic'].get('detail', '')}")
                        # One line at any window width.
                        room = max(10, console.width - len(self.label) - 40)
                        progress.update(
                            task,
                            detail=escape(detail[:room]),
                            total=len(planned) or None,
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


def terraform_event(line: str) -> dict:
    """An event of `terraform apply -json`, or empty for any other output."""
    if not line.startswith("{"):
        return {}
    try:
        event = json.loads(line)
    except ValueError:
        return {}
    return event if isinstance(event, dict) and "@message" in event else {}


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


def title(number: int, name: str) -> None:
    console.print()
    console.rule(f"[bold]{number} of 8  {name}[/]", align="left")


def choose(label: str, options: list[str], default: int) -> int:
    """Arrow keys or the number, then Enter."""
    choices = [questionary.Choice(option, value=i) for i, option in enumerate(options)]
    many = len(options) > 9
    return questionary.select(
        label,
        choices=choices,
        default=choices[default],
        use_shortcuts=not many,
        instruction="(arrow keys, then Enter)" if many else "(arrow keys or number, then Enter)",
    ).unsafe_ask()


def prompt(label: str, default: str) -> str:
    return questionary.text(f"{label}:", default=default).unsafe_ask().strip()


def prompt_required(label: str, default: str = "") -> str:
    return ask_valid(label, default, r".+", "An answer is required.")


def ask_valid(label: str, default: str, pattern: str, hint: str) -> str:
    def check(value: str) -> bool | str:
        return bool(re.fullmatch(pattern, value.strip())) or hint

    return questionary.text(f"{label}:", default=default, validate=check).unsafe_ask().strip()


def secret(label: str, current: str) -> str:
    def check(value: str) -> bool | str:
        return bool(value.strip() or current) or "An answer is required."

    suffix = ", Enter keeps the saved one" if current else ""
    typed = questionary.password(f"{label}{suffix}:", validate=check).unsafe_ask()
    return typed.strip() or current


def yes_no(label: str, *, default: bool) -> bool:
    return questionary.confirm(label, default=default).unsafe_ask()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Your answers are saved. Run `make gcp` to continue.", file=sys.stderr)
        raise SystemExit(130)
