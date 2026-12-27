#!/usr/bin/env python3
from __future__ import annotations

import getpass
import json
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ENV_DIR = ROOT / "infra" / "terraform" / "environments" / "dev"
BACKEND_FILE = ENV_DIR / "backend.hcl"
TFVARS_FILE = ENV_DIR / "terraform.tfvars"
# Non-secret answers cached after each section so an aborted run still
# remembers project_id/region/etc. on the next run. Gitignored.
CACHE_FILE = ENV_DIR / ".setup_gcp_cache.json"


DEFAULT_GEMINI_LLM_MODEL = "gemini-4-hydrogen"


def main() -> int:
    print("Tride GCP setup")
    print("This writes ignored local Terraform files for infra/terraform/environments/dev.")
    print()

    existing = load_existing()
    if existing:
        print("Found answers from a prior run -- shown as defaults in [brackets].")
        print("Press Enter to keep each one.")
        print()

    project_id = prompt_required("GCP project ID", existing.get("project_id", ""))
    print("The region holds the database, files and backups. A region in the EU, for example")
    print("europe-west1, also keeps Gemini requests in the EU.")
    region = prompt("Region", existing.get("region") or "us-central1")
    app_domain = prompt(
        "App domain (leave empty for tride-<lb-ip>.nip.io)",
        existing.get("app_domain", ""),
    )
    # Persist immediately so an abort during the IAP steps below doesn't lose these.
    existing.update(project_id=project_id, region=region, app_domain=app_domain)
    save_cache(existing)

    print()
    print_iap_instructions(project_id)
    print()
    iap_client_id = prompt_required("IAP OAuth client ID", existing.get("iap_oauth_client_id", ""))
    print()
    print("Now add this Authorized redirect URI to the client, then Save")
    print("(this is the exact URI for the client ID you just entered):")
    print(f"  https://iap.googleapis.com/v1/oauth/clientIds/{iap_client_id}:handleRedirect")
    print()
    iap_client_secret = secret_or_keep(
        "IAP OAuth client secret", existing.get("iap_oauth_client_secret", "")
    )
    existing.update(iap_oauth_client_id=iap_client_id, iap_oauth_client_secret=iap_client_secret)
    save_cache(existing)
    cached_members = existing.get("iap_allowed_members") or []
    if cached_members:
        default_member = ""
    else:
        iap_access_email = prompt(
            "Your Google email for IAP access", existing.get("iap_access_email", "")
        )
        if iap_access_email:
            existing["iap_access_email"] = iap_access_email
            save_cache(existing)
        default_member = infer_member_from_email(iap_access_email)
    iap_members = prompt_list(
        "IAP allowed members",
        default=cached_members or ([default_member] if default_member else []),
        example="user:you@example.com, group:team@example.com, domain:example.com",
    )
    existing.update(iap_allowed_members=iap_members)
    save_cache(existing)

    print()
    print("Bootstrap admin email")
    print("The first IAP-admitted visitor whose email matches this becomes")
    print("the admin (by registering once through the app). Leave empty to")
    print("let any IAP visitor claim it (only safe with a narrow IAP list).")
    admin_email = prompt("Admin email", existing.get("bootstrap_admin_email", ""))
    existing.update(bootstrap_admin_email=admin_email)
    save_cache(existing)

    print()
    drive_enabled = yes_no(
        "Configure Google Drive connector now?",
        default=bool(existing.get("google_drive_client_id")),
    )
    drive_client_id = ""
    drive_client_secret = ""
    if drive_enabled:
        print("Use a separate Web OAuth client for the Drive connector.")
        print("Add the redirect URI https://<app domain>/v1/connectors/google-drive/callback.")
        drive_client_id = prompt_required(
            "Google Drive OAuth client ID", existing.get("google_drive_client_id", "")
        )
        drive_client_secret = secret_or_keep(
            "Google Drive OAuth client secret", existing.get("google_drive_client_secret", "")
        )
    existing.update(
        google_drive_client_id=drive_client_id,
        google_drive_client_secret=drive_client_secret,
    )
    save_cache(existing)

    print()
    print("Cloud model provider")
    print("Use Vertex AI Gemini by default, or point Tride at an")
    print("OpenAI-compatible endpoint such as OpenAI, OpenRouter, Together,")
    print("Groq, vLLM, Ollama, or a private gateway.")
    cloud_model_provider = prompt_choice(
        "Cloud model provider",
        existing.get("cloud_model_provider", "gemini"),
        ["gemini", "openai_compat"],
    )
    model_config = collect_model_config(existing, cloud_model_provider)
    existing.update(model_config)
    save_cache(existing)

    write_backend(project_id)
    write_tfvars(
        project_id=project_id,
        region=region,
        app_domain=app_domain,
        iap_client_id=iap_client_id,
        iap_client_secret=iap_client_secret,
        iap_members=iap_members,
        admin_email=admin_email,
        drive_client_id=drive_client_id,
        drive_client_secret=drive_client_secret,
        model_config=model_config,
    )

    print()
    ensure_bootstrap_apis(project_id)
    print()
    ensure_state_bucket(project_id, region)

    print()
    print("Wrote:")
    print(f"  {BACKEND_FILE.relative_to(ROOT)}")
    print(f"  {TFVARS_FILE.relative_to(ROOT)}")

    print()
    if yes_no("Run the deployment now (terraform + image builds + migrate)?", default=True):
        if not run_deploy(project_id, region):
            print()
            print("Deployment stopped before completing. Re-run this script to")
            print("resume -- your answers are cached and idempotent steps will")
            print("skip past anything already done.")
            return 1
        print_post_deploy(admin_email)
    else:
        print()
        print("Skipped. To run later:")
        print("  cd infra/terraform/environments/dev")
        print("  terraform init -backend-config=backend.hcl")
        print("  terraform apply -target=module.artifact_registry")
        for app in ("api", "web", "parse"):
            print("  " + " ".join(build_command(app, project_id, region)))
        print("  terraform apply -var=image_tag=latest -var=web_image_tag=latest")
        print(f"  gcloud run jobs execute migrate --region {region} --wait")
        print_post_deploy(admin_email)
    return 0


def print_post_deploy(admin_email: str) -> None:
    print()
    print("=" * 64)
    if admin_email:
        print(f"  Open the app and register as {admin_email}")
        print("  to claim the first admin account.")
    else:
        print("  Open the app and register; the first IAP-admitted")
        print("  visitor to register becomes the admin.")
    print("=" * 64)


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


def run_deploy(project_id: str, region: str) -> bool:
    """Walk through the post-config deploy steps. Returns False on first failure."""
    steps = [
        Step(
            "terraform init",
            ["terraform", "init", "-input=false", "-backend-config=backend.hcl", "-reconfigure"],
            cwd=ENV_DIR,
        ),
        Step(
            "terraform apply (artifact registry)",
            [
                "terraform",
                "apply",
                "-input=false",
                "-auto-approve",
                "-target=module.artifact_registry",
            ],
            cwd=ENV_DIR,
        ),
        Step(
            "build api image (~5-10 min)",
            build_command("api", project_id, region),
            cwd=ROOT,
            confirm=True,
        ),
        Step(
            "build web image (~2-5 min)",
            build_command("web", project_id, region),
            cwd=ROOT,
        ),
        Step(
            "build parse image (~10-15 min)",
            build_command("parse", project_id, region),
            cwd=ROOT,
        ),
        Step(
            "terraform apply (full stack)",
            [
                "terraform",
                "apply",
                "-input=false",
                "-auto-approve",
                "-var=image_tag=latest",
                "-var=web_image_tag=latest",
            ],
            cwd=ENV_DIR,
        ),
        Step(
            "execute migrate job",
            [
                "gcloud",
                "run",
                "jobs",
                "execute",
                "migrate",
                "--region",
                region,
                "--wait",
                "--project",
                project_id,
            ],
        ),
    ]
    for step in steps:
        if step.confirm and not yes_no(f"Run step: {step.label}?", default=True):
            print(f"Skipped {step.label}; subsequent steps may fail without it.")
            return False
        if not step.run():
            return False
    # Surface the final app URL so the user knows where to register.
    print()
    print("+ terraform output -raw app_url")
    url = subprocess.run(
        ["terraform", "output", "-raw", "app_url"],
        cwd=ENV_DIR,
        check=False,
        capture_output=True,
        text=True,
    )
    if url.returncode == 0 and url.stdout.strip():
        print(f"App URL: {url.stdout.strip()}")
        print("(Managed SSL cert provisioning can take 10-30 minutes on first apply.)")
    return True


class Step:
    def __init__(
        self,
        label: str,
        command: list[str],
        *,
        cwd: Path | None = None,
        confirm: bool = False,
    ) -> None:
        self.label = label
        self.command = command
        self.cwd = cwd
        self.confirm = confirm

    def run(self) -> bool:
        print()
        print(f"=== {self.label} ===")
        print("+ " + " ".join(self.command))
        result = subprocess.run(self.command, cwd=self.cwd, check=False)
        if result.returncode != 0:
            print()
            print(f"!! Step failed (exit {result.returncode}): {self.label}")
            return False
        return True


def prompt(label: str, default: str) -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{label}{suffix}: ").strip()
    return value if value else default


def prompt_required(label: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    while True:
        value = input(f"{label}{suffix}: ").strip()
        if value:
            return value
        if default:
            return default
        print("Value is required.")


def prompt_choice(label: str, default: str, choices: list[str]) -> str:
    choices_text = "|".join(choices)
    while True:
        value = prompt(f"{label} ({choices_text})", default)
        if value in choices:
            return value
        print(f"Choose one of: {', '.join(choices)}")


def prompt_int(label: str, default: int) -> int:
    while True:
        raw = prompt(label, str(default))
        try:
            value = int(raw)
        except ValueError:
            print("Enter a whole number.")
            continue
        if value > 0:
            return value
        print("Value must be greater than zero.")


def secret_required(label: str) -> str:
    while True:
        value = getpass.getpass(f"{label}: ").strip()
        if value:
            return value
        print("Value is required.")


def secret_or_keep(label: str, current: str) -> str:
    """Prompt for a secret, but allow keeping the existing value on re-run."""
    if not current:
        return secret_required(label)
    value = getpass.getpass(f"{label} [Enter to keep existing]: ").strip()
    return value or current


def secret_optional_or_keep(label: str, current: str) -> str:
    if current:
        value = getpass.getpass(f"{label} [Enter to keep existing]: ").strip()
        return value or current
    return getpass.getpass(f"{label} [optional]: ").strip()


def yes_no(label: str, *, default: bool) -> bool:
    suffix = "Y/n" if default else "y/N"
    while True:
        value = input(f"{label} [{suffix}]: ").strip().lower()
        if not value:
            return default
        if value in {"y", "yes"}:
            return True
        if value in {"n", "no"}:
            return False
        print("Answer yes or no.")


def prompt_list(label: str, *, default: list[str], example: str) -> list[str]:
    default_text = ", ".join(default)
    while True:
        suffix = f" [{default_text}]" if default_text else f" ({example})"
        raw = input(f"{label}{suffix}: ").strip()
        values = [item.strip() for item in (raw or default_text).split(",") if item.strip()]
        if values:
            return values
        print("At least one member is required.")


def print_iap_instructions(project_id: str) -> None:
    consent_url = f"https://console.cloud.google.com/auth/overview/create?project={project_id}"
    creds_url = f"https://console.cloud.google.com/auth/clients?project={project_id}"
    bar = "-" * 64
    print("IAP OAuth client (required)")
    print(bar)
    print("IAP needs a dedicated 'Web application' OAuth client. The IAP")
    print("OAuth Admin API was deprecated in July 2025, so Terraform cannot")
    print("create it -- make it by hand once:")
    print()
    print("  1. (Optional) Configure the Google Auth Platform branding /")
    print("     consent screen. SKIP this step if the project already has it.")
    print("     Otherwise open the wizard, fill App name + User support email")
    print("     + the other required fields, agree to the policy, and click")
    print("     Create:")
    print(f"       {consent_url}")
    print()
    print("  2. Create the OAuth client (Clients tab of Google Auth Platform):")
    print(f"       {creds_url}")
    print("     - Create client -> Application type: Web application")
    print("       (name it e.g. 'Tride IAP')")
    print("     - Create, then copy the Client ID and Client secret.")
    print("       You'll paste both at the prompts below.")
    print()
    print("  3. After you enter the Client ID below, this prompt prints the")
    print("     exact Authorized redirect URI to add back to the client.")
    print(bar)


def infer_member_from_email(email: str) -> str:
    if not email:
        return ""
    if re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        return f"user:{email}"
    return email


def load_existing() -> dict:
    """Prefill defaults from a prior run.

    A completed run writes terraform.tfvars (incl. secrets); an aborted run
    still leaves the non-secret cache. Cache is the base, tfvars overrides it.
    """
    values: dict = {}
    if CACHE_FILE.exists():
        try:
            cached = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(cached, dict):
                values.update(cached)
        except (ValueError, OSError):
            pass
    if TFVARS_FILE.exists():
        text = TFVARS_FILE.read_text(encoding="utf-8")
        for key, raw in re.findall(r"^(\w+)\s*=\s*(.+)$", text, flags=re.MULTILINE):
            raw = raw.strip()
            if raw.startswith("["):
                values[key] = [_unescape(item) for item in re.findall(r'"((?:[^"\\]|\\.)*)"', raw)]
            elif raw in {"true", "false"}:
                values[key] = raw == "true"
            elif re.match(r"^-?\d+$", raw):
                values[key] = int(raw)
            else:
                match = re.match(r'"((?:[^"\\]|\\.)*)"', raw)
                if match:
                    values[key] = _unescape(match.group(1))
    return values


def save_cache(answers: dict) -> None:
    """Persist answers (incl. IAP/Drive client secrets) so re-runs can prefill them.

    Same on-disk exposure as the gitignored terraform.tfvars these values end up
    in; the file is locked to the owner. The admin password is never placed in
    ``answers``, so it is not cached here.
    """
    try:
        CACHE_FILE.write_text(json.dumps(answers, indent=2) + "\n", encoding="utf-8")
        CACHE_FILE.chmod(0o600)
    except OSError:
        pass


def _unescape(value: str) -> str:
    return value.replace('\\"', '"').replace("\\\\", "\\")


def write_backend(project_id: str) -> None:
    BACKEND_FILE.write_text(
        f'bucket = "{project_id}-terraform-state"\nprefix = "dev"\n',
        encoding="utf-8",
    )


def write_tfvars(
    *,
    project_id: str,
    region: str,
    app_domain: str,
    iap_client_id: str,
    iap_client_secret: str,
    iap_members: list[str],
    admin_email: str,
    drive_client_id: str,
    drive_client_secret: str,
    model_config: dict,
) -> None:
    lines = [
        f"project_id = {hcl_string(project_id)}",
        f"region     = {hcl_string(region)}",
        f"app_domain = {hcl_string(app_domain)}",
        "",
        f"iap_oauth_client_id     = {hcl_string(iap_client_id)}",
        f"iap_oauth_client_secret = {hcl_string(iap_client_secret)}",
        f"iap_allowed_members     = {hcl_list(iap_members)}",
        "",
        f"bootstrap_admin_email = {hcl_string(admin_email)}",
        "",
        f"google_drive_client_id      = {hcl_string(drive_client_id)}",
        f"google_drive_client_secret  = {hcl_string(drive_client_secret)}",
        "",
        'jwt_secret             = ""',
        'connector_token_secret = ""',
        "",
        f"cloud_model_provider = {hcl_string(model_config['cloud_model_provider'])}",
        f"cloud_gemini_llm_model   = {hcl_string(model_config['cloud_gemini_llm_model'])}",
        f"cloud_gemini_embed_model = {hcl_string(model_config['cloud_gemini_embed_model'])}",
        "",
        f"cloud_openai_base_url      = {hcl_string(model_config['cloud_openai_base_url'])}",
        f"cloud_openai_api_key       = {hcl_string(model_config['cloud_openai_api_key'])}",
        f"cloud_openai_llm_model     = {hcl_string(model_config['cloud_openai_llm_model'])}",
        f"cloud_openai_embed_model   = {hcl_string(model_config['cloud_openai_embed_model'])}",
        f"cloud_openai_embedding_dim = {model_config['cloud_openai_embedding_dim']}",
        f"cloud_openai_llm_base_url    = {hcl_string(model_config['cloud_openai_llm_base_url'])}",
        f"cloud_openai_llm_api_key     = {hcl_string(model_config['cloud_openai_llm_api_key'])}",
        f"cloud_openai_embed_base_url  = {hcl_string(model_config['cloud_openai_embed_base_url'])}",
        f"cloud_openai_embed_api_key   = {hcl_string(model_config['cloud_openai_embed_api_key'])}",
        f"cloud_openai_llm_auth_mode   = {hcl_string(model_config['cloud_openai_llm_auth_mode'])}",
        f"cloud_openai_embed_auth_mode = {hcl_string(model_config['cloud_openai_embed_auth_mode'])}",
        "",
        "use_private_inference = false",
        'inference_image_tag   = "latest"',
        'embed_image_tag       = "latest"',
    ]
    TFVARS_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def current_llm_model(saved: str) -> str:
    """The saved model, unless it is an old default that Google has retired."""
    return DEFAULT_GEMINI_LLM_MODEL if saved in ("", "gemini-2.5-flash") else saved


def collect_model_config(existing: dict, cloud_model_provider: str) -> dict:
    config = {
        "cloud_model_provider": cloud_model_provider,
        "cloud_gemini_llm_model": current_llm_model(existing.get("cloud_gemini_llm_model", "")),
        "cloud_gemini_embed_model": existing.get(
            "cloud_gemini_embed_model", "gemini-embedding-001"
        ),
        "cloud_openai_base_url": existing.get("cloud_openai_base_url", "https://api.openai.com/v1"),
        "cloud_openai_api_key": existing.get("cloud_openai_api_key", ""),
        "cloud_openai_llm_model": existing.get("cloud_openai_llm_model", "gpt-4o-mini"),
        "cloud_openai_embed_model": existing.get(
            "cloud_openai_embed_model", "text-embedding-3-small"
        ),
        "cloud_openai_embedding_dim": existing.get("cloud_openai_embedding_dim", 1536),
        "cloud_openai_llm_base_url": existing.get("cloud_openai_llm_base_url", ""),
        "cloud_openai_llm_api_key": existing.get("cloud_openai_llm_api_key", ""),
        "cloud_openai_embed_base_url": existing.get("cloud_openai_embed_base_url", ""),
        "cloud_openai_embed_api_key": existing.get("cloud_openai_embed_api_key", ""),
        "cloud_openai_llm_auth_mode": existing.get("cloud_openai_llm_auth_mode", "static"),
        "cloud_openai_embed_auth_mode": existing.get("cloud_openai_embed_auth_mode", "static"),
    }

    if cloud_model_provider == "gemini":
        config["cloud_gemini_llm_model"] = prompt(
            "Cloud Gemini LLM model", config["cloud_gemini_llm_model"]
        )
        config["cloud_gemini_embed_model"] = prompt(
            "Cloud Gemini embedding model", config["cloud_gemini_embed_model"]
        )
        return config

    config["cloud_openai_base_url"] = prompt_required(
        "OpenAI-compatible base URL", config["cloud_openai_base_url"]
    )
    config["cloud_openai_api_key"] = secret_optional_or_keep(
        "OpenAI-compatible API key", config["cloud_openai_api_key"]
    )
    config["cloud_openai_llm_model"] = prompt_required(
        "LLM model", config["cloud_openai_llm_model"]
    )
    config["cloud_openai_embed_model"] = prompt_required(
        "Embedding model", config["cloud_openai_embed_model"]
    )
    config["cloud_openai_embedding_dim"] = prompt_int(
        "Embedding dimension", int(config["cloud_openai_embedding_dim"])
    )
    config["cloud_openai_llm_auth_mode"] = prompt_choice(
        "LLM auth mode",
        config["cloud_openai_llm_auth_mode"],
        ["static", "oidc_gcp"],
    )
    config["cloud_openai_embed_auth_mode"] = prompt_choice(
        "Embedding auth mode",
        config["cloud_openai_embed_auth_mode"],
        ["static", "oidc_gcp"],
    )

    separate_endpoints = yes_no(
        "Use separate LLM and embedding endpoints?",
        default=bool(
            config["cloud_openai_llm_base_url"]
            or config["cloud_openai_embed_base_url"]
            or config["cloud_openai_llm_api_key"]
            or config["cloud_openai_embed_api_key"]
        ),
    )
    if separate_endpoints:
        config["cloud_openai_llm_base_url"] = prompt(
            "LLM base URL (empty = shared)", config["cloud_openai_llm_base_url"]
        )
        config["cloud_openai_llm_api_key"] = secret_optional_or_keep(
            "LLM API key", config["cloud_openai_llm_api_key"]
        )
        config["cloud_openai_embed_base_url"] = prompt(
            "Embedding base URL (empty = shared)", config["cloud_openai_embed_base_url"]
        )
        config["cloud_openai_embed_api_key"] = secret_optional_or_keep(
            "Embedding API key", config["cloud_openai_embed_api_key"]
        )
    else:
        config["cloud_openai_llm_base_url"] = ""
        config["cloud_openai_llm_api_key"] = ""
        config["cloud_openai_embed_base_url"] = ""
        config["cloud_openai_embed_api_key"] = ""

    return config


def hcl_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def hcl_list(values: list[str]) -> str:
    return "[" + ", ".join(hcl_string(value) for value in values) + "]"


def ensure_bootstrap_apis(project_id: str) -> None:
    """Enable the meta-APIs Terraform itself needs to manage other services.

    Without these enabled up front, `google_project_service` (which is how
    Terraform turns on the rest) fails with SERVICE_DISABLED on a fresh project.
    """
    print("Enabling bootstrap APIs (cloudresourcemanager, serviceusage, iam)...")
    run(
        [
            "gcloud",
            "services",
            "enable",
            "cloudresourcemanager.googleapis.com",
            "serviceusage.googleapis.com",
            "iam.googleapis.com",
            "--project",
            project_id,
        ],
        check=True,
    )


def ensure_state_bucket(project_id: str, region: str) -> None:
    bucket = f"gs://{project_id}-terraform-state"
    commands = [
        ["gcloud", "services", "enable", "storage.googleapis.com", "--project", project_id],
        [
            "gcloud",
            "storage",
            "buckets",
            "describe",
            bucket,
            "--project",
            project_id,
        ],
    ]
    if not run(commands[0]):
        return
    if run(commands[1]):
        print(f"State bucket already exists: {bucket}")
    else:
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
            ],
            check=True,
        )
    run(["gcloud", "storage", "buckets", "update", bucket, "--versioning"], check=True)


def run(command: list[str], *, check: bool = False) -> bool:
    print("+ " + " ".join(command))
    result = subprocess.run(command, check=False)
    if check and result.returncode != 0:
        raise SystemExit(result.returncode)
    return result.returncode == 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nCanceled.", file=sys.stderr)
        raise SystemExit(130)
