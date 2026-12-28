"""What the service for agents loads before it can answer. On Cloud Run it starts again after
every quiet period, and an agent that waits too long goes on without Tride."""

from __future__ import annotations

import json
import os
import subprocess
import sys

_SLOW = ("google.genai", "openai", "langgraph", "langchain_core")


def test_agent_service_starts_without_model_libraries():
    code = (
        f"import json, sys, api.main; print(json.dumps([m for m in {_SLOW!r} if m in sys.modules]))"
    )

    result = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", code],
        env={**os.environ, "AGENTS_ONLY": "true", "PYTHONPATH": os.pathsep.join(sys.path)},
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.splitlines()[-1]) == []
