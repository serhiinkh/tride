"""Smoke-test fixtures.

These tests run against a *live* stack — start `make dev` and `make worker` in
two terminals before invoking `make smoke`. The API URL defaults to
http://127.0.0.1:8000 and can be overridden via SMOKE_API_URL.
"""

from __future__ import annotations

import os
import secrets
import subprocess

import httpx
import pytest


@pytest.fixture(scope="session")
def api_url() -> str:
    url = os.environ.get("SMOKE_API_URL", "http://127.0.0.1:8000")
    try:
        httpx.get(f"{url}/healthz", timeout=2.0).raise_for_status()
    except (httpx.HTTPError, httpx.ConnectError) as e:
        pytest.exit(
            f"smoke tests require API to be reachable at {url}.\n"
            f"start it with `make dev` (and `make worker` for ingestion tests).\n"
            f"  underlying error: {e}",
            returncode=2,
        )
    return url


@pytest.fixture(scope="session")
def workspace_name() -> str:
    return f"smoke-{secrets.token_hex(4)}"


@pytest.fixture(scope="session")
def api_key(workspace_name: str) -> str:
    """Mints a fresh API key via the cli for an isolated workspace."""
    result = subprocess.run(
        [
            "uv", "run", "--package", "cli",
            "python", "-m", "cli.main",
            "create-api-key", "--workspace", workspace_name, "--label", "smoke",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    for line in result.stdout.splitlines():
        token = line.strip()
        if token.startswith("rag_"):
            return token
    raise RuntimeError(f"could not parse API key from cli output:\n{result.stdout}")


@pytest.fixture()
def client(api_url: str, api_key: str) -> httpx.Client:
    """Authenticated httpx client scoped to one test."""
    with httpx.Client(
        base_url=api_url,
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    ) as c:
        yield c
