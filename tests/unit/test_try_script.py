"""The script that starts a Tride to try out, in `apps/site/public/try.sh`."""

from __future__ import annotations

import os
import pty
import re
import select
import signal
import subprocess
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "apps/site/public/try.sh"
TEXT = SCRIPT.read_text()
COMPOSE = yaml.safe_load(re.search(r"<< 'YAML'\n(.*?)\nYAML\n", TEXT, re.S)[1])


def _run(command: str, **env: str) -> subprocess.CompletedProcess[str]:
    """Run functions of the script without starting it."""
    functions = TEXT.removesuffix('main "$@"\n')
    return subprocess.run(
        ["bash", "-c", f"{functions}\n{command}"],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": "/nowhere", **env},
    )


def test_a_download_that_breaks_off_runs_nothing() -> None:
    assert TEXT.endswith('\nmain "$@"\n')
    assert TEXT.count('\nmain "$@"\n') == 1


def test_only_the_web_app_can_be_reached_and_only_from_this_computer() -> None:
    ports = {name: s["ports"] for name, s in COMPOSE["services"].items() if "ports" in s}
    assert ports == {"web": ["127.0.0.1:${TRIDE_PORT}:8080"]}


def test_every_image_has_the_version_of_the_release() -> None:
    images = {service["image"] for service in COMPOSE["services"].values()}
    assert images == {
        f"${{TRIDE_IMAGES}}/{name}:${{TRIDE_VERSION}}"
        for name in ("api", "parse", "postgres", "web")
    }


def test_the_api_gets_the_same_requests_as_in_the_cloud() -> None:
    terraform = (ROOT / "infra/terraform/environments/dev/main.tf").read_text()
    cloud = {
        path.removesuffix("*")
        for paths in re.findall(r"^\s+paths\s+= \[(.*)\]", terraform, re.M)
        for path in re.findall(r'"([^"]+)"', paths)
    }
    rules = COMPOSE["configs"]["api_requests"]["content"]
    here = set(re.findall(r"location (?:=|\^~) (\S+) \{ proxy_pass", rules))
    assert cloud and here == cloud


@pytest.mark.parametrize("provider", ["gemini", "local"])
def test_settings_can_only_be_read_by_this_person(tmp_path, provider) -> None:
    result = _run(
        f"ANSWERS={provider}; EMBEDS={provider}; DECIDES={provider}; KEY_gemini=secret-key; "
        "VERSION=1.2.3; SIZE=768; write_settings",
        HOME=str(tmp_path),
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    file = tmp_path / ".tride-try/.env"
    settings = dict(line.split("=", 1) for line in file.read_text().splitlines())
    assert file.stat().st_mode & 0o777 == 0o600
    assert (settings["TRIDE_VERSION"], settings["EMBEDDING_DIM"]) == ("1.2.3", "768")
    made = [settings[n] for n in ("POSTGRES_PASSWORD", "JWT_SECRET", "CONNECTOR_TOKEN_SECRET")]
    assert len(set(made)) == 3 and all(re.fullmatch(r"[0-9a-f]{64}", value) for value in made)
    if provider == "gemini":
        assert settings["GEMINI_API_KEY"] == "secret-key"
    else:
        # A model server on this computer has another address inside a container.
        assert settings["OPENAI_LLM_BASE_URL"] == "http://host.docker.internal:11434/v1"
        assert settings["CHAT_DECISION_MODEL"] == "tride-d3:2b"


@pytest.mark.parametrize("value", ["", "two words", 'quote"', "$HOME", "`id`", "a\nB=c", "a#b"])
def test_values_that_would_change_the_settings_file_are_refused(value) -> None:
    result = _run('is_valid "The key" "$VALUE" && echo passed', VALUE=value)
    assert result.returncode == 1 and "passed" not in result.stdout
    assert "The key" in result.stdout


def test_normal_keys_and_addresses_are_accepted() -> None:
    for value in ("AIza-Sy_x", "sk-proj-a_B-1", "http://localhost:11434/v1", "qwen2.5:14b"):
        assert "passed" in _run('is_valid "x" "$VALUE" && echo passed', VALUE=value).stdout


# --- The menu, with made-up Docker, AI services and Ollama ---

DOWN, ESC, ENTER = "\x1b[B", "\x1b", "\r"


def _walk(home: Path, *steps: tuple[str, str], **env: str) -> tuple[str, int]:
    """Start the script through a pipe, as people do. Each step waits for a text and then
    presses keys. Returns what was on the screen and how the script ended."""
    variables = {
        "PATH": f"{ROOT}/tests/try_script/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(home),
        "TERM": "xterm",
        "TRIDE_PORT": "15987",
        **env,
    }
    process, terminal = pty.fork()
    if process == 0:
        os.execve("/bin/bash", ["bash", "-c", f"cat '{SCRIPT}' | bash"], variables)
    screen, seen, waiting, end = "", 0, list(steps), time.monotonic() + 30
    while True:
        if time.monotonic() > end:
            os.kill(process, signal.SIGKILL)
            os.waitpid(process, 0)
            pytest.fail(f"the script waits, expected {waiting[:1]}, screen: {screen[-1500:]}")
        if select.select([terminal], [], [], 0.1)[0]:
            try:
                data = os.read(terminal, 8192)
            except OSError:
                break
            if not data:
                break
            screen += data.decode(errors="replace")
        elif waiting and waiting[0][0] in screen[seen:]:
            seen = len(screen)
            os.write(terminal, waiting.pop(0)[1].encode())
    os.close(terminal)
    status = os.waitstatus_to_exitcode(os.waitpid(process, 0)[1])
    assert not waiting, f"never asked: {waiting}"
    return screen, status


def _settings(home: Path) -> dict[str, str]:
    lines = (home / ".tride-try/.env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines)


def test_gemini_from_the_first_question_to_deleting(tmp_path) -> None:
    screen, status = _walk(
        tmp_path,
        ("Which AI", ENTER),
        ("API key", "wrong-secret\n"),
        ("What now", ENTER),
        ("Which AI", ENTER),
        ("API key", "right-secret\n"),
        ("Start Tride with", ENTER),
    )
    assert status == 0 and "Tride is ready: http://localhost:15987" in screen
    assert "does not accept this key" in screen and "right-secret" not in screen
    assert _settings(tmp_path)["GEMINI_API_KEY"] == "right-secret"

    screen, status = _walk(tmp_path, ("What do you want", "3" + ENTER))
    assert status == 0 and "Stopping Tride" in screen
    screen, status = _walk(tmp_path, ("not running", "1" + ENTER))
    assert status == 0 and "Tride is ready" in screen

    # Enter alone keeps it.
    screen, status = _walk(tmp_path, ("What do you want", "5" + ENTER), ("Delete all", ENTER))
    assert status == 1 and (tmp_path / ".tride-try").exists()
    _, status = _walk(
        tmp_path, ("What do you want", "5" + ENTER), ("Delete all", DOWN), ("2)", ENTER)
    )
    assert status == 0 and not (tmp_path / ".tride-try").exists()


def test_open_source_models_on_this_computer(tmp_path) -> None:
    screen, status = _walk(tmp_path, ("Which AI", "3" + ENTER), ("Start Tride with", ENTER))
    assert status == 0 and "They can be slow." in screen
    for model in ("qwen3.5:4b", "bge-m3", "d3:2b"):
        assert f"pull {model}" in screen
    settings = _settings(tmp_path)
    assert settings["OPENAI_LLM_BASE_URL"] == "http://host.docker.internal:11434/v1"
    assert (settings["OPENAI_LLM_MODEL"], settings["EMBEDDING_DIM"]) == ("tride-qwen3.5:4b", "4")
    assert settings["DECISION_PROVIDER"] == "ollama"
    assert settings["CHAT_DECISION_MODEL"] == "tride-d3:2b"
    assert settings["OPENAI_REASONING_EFFORT"] == "none"


def test_open_source_models_need_enough_memory(tmp_path) -> None:
    screen, status = _walk(tmp_path, ("Which AI", "3" + ENTER), ("Which AI", ESC), FAKE_RAM="8")
    assert status == 1 and "16 GB of memory, and this one has 8 GB" in screen


def test_other_computers_get_no_open_source_models(tmp_path) -> None:
    screen, status = _walk(tmp_path, ("Which AI", ESC), FAKE_APPLE="0")
    assert status == 1 and "need a Mac with an Apple chip" in screen
    assert "Open source models   " not in screen and "3) Mix" in screen
    screen, status = _walk(tmp_path, FAKE_APPLE="0", TRIDE_PROVIDER="local")
    assert status == 1 and "need a Mac with an Apple chip" in screen


def test_models_of_different_providers(tmp_path) -> None:
    screen, status = _walk(
        tmp_path,
        ("Which AI", "4" + ENTER),
        ("writes the answers", "1" + ENTER),
        ("searchable", "2" + ENTER),
        ("small decisions", "3" + ENTER),
        ("Gemini API key", "google-key\n"),
        ("OpenAI API key", "other-key\n"),
        ("Start Tride with", ENTER),
    )
    assert status == 0 and "pull d3:2b" in screen and "pull qwen" not in screen
    before = _settings(tmp_path)
    assert (before["LLM_PROVIDER"], before["GEMINI_API_KEY"]) == ("gemini", "google-key")
    assert before["OPENAI_EMBED_API_KEY"] == "other-key"
    assert before["DECISION_PROVIDER"] == "ollama" and "OPENAI_LLM_API_KEY" not in before

    # Later, with the saved keys. Secrets and the embedding model stay.
    screen, status = _walk(
        tmp_path,
        ("What do you want", "2" + ENTER),
        ("want to change", "1" + ENTER),
        ("writes the answers", "2" + ENTER),
    )
    assert status == 0 and "Tride is ready" in screen and "Create a key" not in screen
    after = _settings(tmp_path)
    assert after["OPENAI_LLM_MODEL"] == "gpt-6-luna" and after["OPENAI_LLM_API_KEY"] == "other-key"
    same = ("JWT_SECRET", "POSTGRES_PASSWORD", "EMBEDDING_DIM", "OPENAI_EMBED_MODEL")
    assert [after[name] for name in same] == [before[name] for name in same]

    screen, status = _walk(
        tmp_path,
        ("What do you want", "2" + ENTER),
        ("want to change", "2" + ENTER),
        ("small decisions", "4" + ENTER),
    )
    assert status == 0 and _settings(tmp_path)["CHAT_DECISION_MODEL"] == "off"


def test_a_model_that_does_not_answer_changes_nothing(tmp_path) -> None:
    _walk(tmp_path, ("Which AI", ENTER), ("API key", "a-key\n"), ("Start Tride with", ENTER))
    before = _settings(tmp_path)
    screen, status = _walk(
        tmp_path,
        ("What do you want", "2" + ENTER),
        ("want to change", "1" + ENTER),
        ("writes the answers", "2" + ENTER),
        ("OpenAI API key", "wrong\n"),
        ("want to change", "3" + ENTER),
    )
    assert status == 0 and "does not accept this key" in screen
    assert _settings(tmp_path) == before


def test_every_question_leads_back(tmp_path) -> None:
    screen, status = _walk(
        tmp_path,
        ("Which AI", "3" + ENTER),
        ("Is Ollama", "2" + ENTER),
        ("Which AI", "1" + ENTER),
        ("API key", "\n"),
        ("Which AI", "1" + ENTER),
        ("API key", "a-key\n"),
        ("Start Tride with", "2" + ENTER),
        ("Which AI", ESC),
        FAKE_OLLAMA_OFF="1",
    )
    assert status == 1 and "Nothing was started" in screen
    assert not (tmp_path / ".tride-try").exists()


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"FAKE_DOCKER_OFF": "1"}, "not running"),
        ({"FAKE_COMPOSE": "2.23.0"}, "2.24 or newer"),
        ({"FAKE_MEMORY": "2000000000"}, "at least 4 GB"),
    ],
)
def test_a_computer_that_is_not_ready_says_why(tmp_path, env, message) -> None:
    screen, status = _walk(tmp_path, **env)
    assert status == 1 and message in screen


def test_a_failed_start_can_be_deleted(tmp_path) -> None:
    screen, status = _walk(
        tmp_path,
        ("Which AI", ENTER),
        ("API key", "a-key\n"),
        ("Start Tride with", ENTER),
        FAKE_START_FAILS="1",
    )
    assert status == 1 and "did not start" in screen
    screen, status = _walk(tmp_path, ("not running", "4" + ENTER), ("Delete all", "2" + ENTER))
    assert status == 0 and not (tmp_path / ".tride-try").exists()


def test_without_a_terminal_everything_comes_from_the_environment(tmp_path) -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "start"],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        env={
            "PATH": f"{ROOT}/tests/try_script/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": str(tmp_path),
            "TRIDE_PORT": "15987",
            "TRIDE_PROVIDER": "openai",
            "TRIDE_API_KEY": "a-key",
        },
    )
    assert (result.returncode, result.stderr) == (0, "")
    assert "Tride is ready" in result.stdout and "\x1b" not in result.stdout
    assert "The models work" in result.stdout
    lines = (tmp_path / ".tride-try/.env").read_text().splitlines()
    assert {
        "OPENAI_REASONING_EFFORT=none",
        "DECISION_PROVIDER=openai",
        "CHAT_DECISION_MODEL=gpt-6-luna",
    } <= set(lines)


def test_the_guide_exists_and_names_every_choice() -> None:
    page = (ROOT / "apps/docs/content/docs/try-tride.mdx").read_text()
    assert 'GUIDE="https://serhiinkh.github.io/tride/docs/try-tride"' in TEXT
    for choice in ("Gemini", "OpenAI", "Open source models"):
        assert f'"{choice}  ' in TEXT and f"\n- **{choice}:**" in page


def test_an_embedding_model_that_does_not_fit_stops_before_the_start(tmp_path) -> None:
    screen, status = _walk(
        tmp_path,
        ("Which AI", "2" + ENTER),
        ("API key", "a-key\n"),
        ("What now", "2" + ENTER),
        TRIDE_EMBED_MODEL="large",
    )
    assert status == 1 and "3072 numbers, and Tride can use up to 2000" in screen


def test_a_key_is_asked_only_once_but_again_when_it_was_refused(tmp_path) -> None:
    screen, status = _walk(
        tmp_path,
        ("Which AI", "2" + ENTER),
        ("API key", "wrong\n"),
        ("What now", "1" + ENTER),
        ("Which AI", "2" + ENTER),
        ("API key", "a-key\n"),
        ("Start Tride with this setup", "2" + ENTER),
        ("Which AI", "2" + ENTER),
        ("Start Tride with this setup", "3" + ENTER),
    )
    assert status == 1 and "Using the OpenAI key you entered" in screen
    assert screen.count("Create a key at") == 2 and "a-key" not in screen
    assert not (tmp_path / ".tride-try").exists()
