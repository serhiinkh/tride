"""Agent eval harness.

Drives the live API end-to-end: registers / logs in as the dev admin,
finds the named project, sends each question in `questions.yaml`, and
scores the response on three axes:

  1. Deterministic substring checks (`expected_must_mention`).
  2. Hard floors (`expected_min_citations`, `expected_min_words`).
  3. LLM-as-judge — Gemini Pro grades the answer 1-5 against the
     question's `rubric`, with a one-sentence justification.

Results are written to `tests/eval/results-<timestamp>.json` for diff /
trend tracking. The exit code is 0 if every question passed all
deterministic checks; non-zero otherwise (the LLM-judge score is
informational, not gating).

Prereqs:
  - `make dev` + `make worker` running.
  - The dev admin (`make seed-admin`) exists.
  - The project named in each question's `project_name` exists with
    docs ingested. (Edit questions.yaml to your corpus.)

Usage:
  make eval
  # or directly:
  uv run --group dev python tests/eval/run_eval.py [--question ID]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml

from engine.providers import get_llm_provider

log = logging.getLogger("eval")
logging.basicConfig(level=logging.INFO, format="%(message)s")


# Resolution order: explicit EVAL_API_URL / SMOKE_API_URL overrides → shared
# API_URL from .env → hardcoded fallback. Single .env edit retargets all of
# smoke / eval / Makefile.
API_URL = os.environ.get(
    "EVAL_API_URL",
    os.environ.get(
        "SMOKE_API_URL",
        os.environ.get("API_URL", "http://127.0.0.1:18000"),
    ),
)
ADMIN_EMAIL = os.environ.get("TRIDE_ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.environ.get("TRIDE_ADMIN_PASSWORD", "tride-admin-password-12345")
QUESTIONS_PATH = Path(__file__).parent / "questions.yaml"
RESULTS_DIR = Path(__file__).parent

# How long to wait per question before bailing. The graph runs planner
# + walker + searcher + deep_diver + synthesizer; for overview-style
# questions on Gemini Flash this lands in 8-15s, so 60s is plenty.
PER_QUESTION_TIMEOUT_S = 90.0


_JUDGE_SYSTEM = (
    "You are an objective evaluator for a knowledge-base assistant. You "
    "grade an answer against a rubric on a 1-5 scale:\n"
    "  5 — fully addresses the rubric with specific, well-cited evidence\n"
    "  4 — addresses the rubric with minor gaps\n"
    "  3 — partially addresses the rubric; some specifics, some hand-waving\n"
    "  2 — vague or generic; misses most of what the rubric asks for\n"
    "  1 — fails the rubric entirely (wrong topic, refusal, hallucination)\n\n"
    "Output strict JSON: {\"score\": <int>, \"reason\": \"<one sentence>\"}"
)


def _judge_prompt(question: str, answer: str, rubric: str) -> str:
    return (
        f"Question: {question}\n\n"
        f"Answer:\n{answer}\n\n"
        f"Rubric: {rubric.strip()}\n\n"
        "Output JSON only."
    )


# --- API helpers -----------------------------------------------------


def _login(client: httpx.Client) -> None:
    r = client.post(
        f"{API_URL}/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    if r.status_code != 200:
        raise SystemExit(
            f"login failed ({r.status_code}): {r.text}\n"
            f"hint: run `make seed-admin` first"
        )


def _find_project(client: httpx.Client, name: str) -> dict[str, Any]:
    r = client.get(f"{API_URL}/v1/projects")
    r.raise_for_status()
    projects = r.json().get("items") or r.json()
    for p in projects:
        if p.get("name", "").casefold() == name.casefold():
            return p
    available = [p.get("name") for p in projects]
    raise SystemExit(
        f"project named {name!r} not found. available: {available}\n"
        f"hint: edit tests/eval/questions.yaml to match your corpus"
    )


def _create_chat(client: httpx.Client, project_id: str) -> str:
    r = client.post(
        f"{API_URL}/v1/projects/{project_id}/chats",
        json={"title": f"eval-{datetime.now(timezone.utc).isoformat()}"},
    )
    r.raise_for_status()
    return r.json()["id"]


def _stream_message(
    client: httpx.Client, chat_id: str, content: str
) -> dict[str, Any]:
    """Send a message via the streaming endpoint and accumulate every
    event into a result dict: {answer, citations, tool_events,
    intent_observed}. Times out after PER_QUESTION_TIMEOUT_S."""
    answer_parts: list[str] = []
    citations: list[dict] = []
    tool_events: list[dict] = []
    intent_observed: str | None = None
    start = time.time()

    with client.stream(
        "POST",
        f"{API_URL}/v1/chats/{chat_id}/messages/stream",
        json={"content": content},
        timeout=PER_QUESTION_TIMEOUT_S,
    ) as r:
        if r.status_code != 200:
            return {
                "answer": "",
                "citations": [],
                "tool_events": [],
                "error": f"HTTP {r.status_code}: {r.read().decode(errors='replace')[:200]}",
            }

        event_name: str | None = None
        for raw in r.iter_lines():
            if not raw:
                event_name = None
                continue
            if raw.startswith("event:"):
                event_name = raw.removeprefix("event:").strip()
                continue
            if not raw.startswith("data:"):
                continue
            payload = raw.removeprefix("data:").strip()
            if not payload:
                continue
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                continue
            if event_name == "token":
                answer_parts.append(data.get("text", ""))
            elif event_name == "citations":
                citations = data.get("citations", [])
            elif event_name == "assistant":
                # Authoritative final state — overrides accumulators.
                content_field = data.get("content", "")
                if content_field:
                    answer_parts = [content_field]
                if data.get("citations"):
                    citations = data["citations"]
                if data.get("tool_events"):
                    tool_events = data["tool_events"]
            elif event_name == "tool_call":
                tool_events.append({
                    "id": data.get("id"),
                    "name": data.get("name"),
                    "arguments": data.get("arguments", {}),
                })

    elapsed = time.time() - start
    return {
        "answer": "".join(answer_parts),
        "citations": citations,
        "tool_events": tool_events,
        "intent_observed": intent_observed,
        "elapsed_s": round(elapsed, 1),
    }


# --- scoring ---------------------------------------------------------


@dataclass
class Score:
    question_id: str
    intent_expected: str
    deterministic_pass: bool
    must_mention_misses: list[str] = field(default_factory=list)
    citation_count: int = 0
    word_count: int = 0
    judge_score: int | None = None  # 1-5 from LLM judge
    judge_reason: str = ""
    error: str | None = None
    elapsed_s: float = 0.0
    answer_preview: str = ""


def _score(question: dict[str, Any], result: dict[str, Any]) -> Score:
    s = Score(
        question_id=question["id"],
        intent_expected=question["intent"],
        deterministic_pass=True,
        elapsed_s=result.get("elapsed_s", 0.0),
        answer_preview=(result.get("answer") or "")[:200],
        error=result.get("error"),
    )

    if result.get("error"):
        s.deterministic_pass = False
        return s

    answer = result.get("answer", "") or ""
    answer_lower = answer.casefold()

    # Substring checks
    for needle in question.get("expected_must_mention") or []:
        if needle.casefold() not in answer_lower:
            s.must_mention_misses.append(needle)
    if s.must_mention_misses:
        s.deterministic_pass = False

    # Citation count
    s.citation_count = len(result.get("citations") or [])
    min_cits = int(question.get("expected_min_citations", 0))
    if s.citation_count < min_cits:
        s.deterministic_pass = False

    # Word count (rough — split on whitespace)
    s.word_count = len(answer.split())
    min_words = int(question.get("expected_min_words", 0))
    if s.word_count < min_words:
        s.deterministic_pass = False

    return s


def _judge(question: dict[str, Any], result: dict[str, Any]) -> tuple[int | None, str]:
    """LLM-as-judge — informational only, never gates the run."""
    rubric = (question.get("rubric") or "").strip()
    if not rubric or not result.get("answer"):
        return None, ""
    llm = get_llm_provider()
    try:
        raw = llm.generate(
            _JUDGE_SYSTEM,
            _judge_prompt(question["question"], result["answer"], rubric),
        )
        # Tolerant parse: same forgiving pattern as planner / summarization.
        import re
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("```")[1] if text.count("```") >= 2 else text
            if text.startswith("json"):
                text = text[4:]
            text = text.strip("` \n")
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return None, f"judge parse failed: {raw[:80]!r}"
        data = json.loads(match.group(0))
        score = int(data.get("score", 0))
        reason = str(data.get("reason", ""))[:240]
        return (score if 1 <= score <= 5 else None), reason
    except Exception as e:  # noqa: BLE001
        return None, f"judge error: {type(e).__name__}: {e}"


# --- main ------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Agent eval runner.")
    parser.add_argument(
        "--question",
        action="append",
        help="Run only the given question id(s). Repeatable.",
    )
    parser.add_argument(
        "--no-judge",
        action="store_true",
        help="Skip the LLM-as-judge pass (faster, deterministic-only).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="Override results output path. Default: tests/eval/results-<ts>.json",
    )
    args = parser.parse_args(argv)

    questions = yaml.safe_load(QUESTIONS_PATH.read_text())
    if args.question:
        wanted = set(args.question)
        questions = [q for q in questions if q["id"] in wanted]
        if not questions:
            log.error("no questions matched: %s", args.question)
            return 2

    log.info("eval: %d question(s), api=%s", len(questions), API_URL)

    with httpx.Client(follow_redirects=True) as client:
        _login(client)

        # Resolve all distinct project_name values to project_id once.
        project_ids: dict[str, str] = {}
        for q in questions:
            name = q["project_name"]
            if name not in project_ids:
                project_ids[name] = _find_project(client, name)["id"]

        scores: list[Score] = []
        for q in questions:
            log.info("--- %s [%s]: %s", q["id"], q["intent"], q["question"][:80])
            project_id = project_ids[q["project_name"]]
            chat_id = _create_chat(client, project_id)

            # Send any prior turns first; they go into the history the
            # eval question will see.
            for prior in q.get("priors") or []:
                log.info("    prior: %s", prior[:60])
                _stream_message(client, chat_id, prior)

            result = _stream_message(client, chat_id, q["question"])
            score = _score(q, result)
            if not args.no_judge:
                score.judge_score, score.judge_reason = _judge(q, result)
            scores.append(score)

            status = "✔" if score.deterministic_pass else "✘"
            judge_str = (
                f" judge={score.judge_score}/5"
                if score.judge_score is not None
                else ""
            )
            log.info(
                "    %s det=%s cits=%d words=%d%s (%.1fs) %s",
                status,
                "pass" if score.deterministic_pass else "FAIL",
                score.citation_count,
                score.word_count,
                judge_str,
                score.elapsed_s,
                f"misses={score.must_mention_misses}" if score.must_mention_misses else "",
            )

    # Aggregate per intent
    by_intent: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"total": 0, "det_pass": 0, "judge_sum": 0, "judge_n": 0}
    )
    for s in scores:
        bucket = by_intent[s.intent_expected]
        bucket["total"] += 1
        if s.deterministic_pass:
            bucket["det_pass"] += 1
        if s.judge_score is not None:
            bucket["judge_sum"] += s.judge_score
            bucket["judge_n"] += 1
    aggregate = {
        intent: {
            "total": v["total"],
            "deterministic_pass_rate": v["det_pass"] / v["total"] if v["total"] else None,
            "judge_avg": (v["judge_sum"] / v["judge_n"]) if v["judge_n"] else None,
        }
        for intent, v in by_intent.items()
    }

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_path = args.out or (RESULTS_DIR / f"results-{timestamp}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(
            {
                "timestamp": timestamp,
                "api_url": API_URL,
                "per_question": [s.__dict__ for s in scores],
                "aggregate_by_intent": aggregate,
                "summary": {
                    "total": len(scores),
                    "deterministic_passed": sum(1 for s in scores if s.deterministic_pass),
                    "judged": sum(1 for s in scores if s.judge_score is not None),
                    "judge_avg": (
                        sum(s.judge_score for s in scores if s.judge_score)
                        / max(1, sum(1 for s in scores if s.judge_score is not None))
                    )
                    if any(s.judge_score for s in scores)
                    else None,
                },
            },
            indent=2,
        )
    )
    log.info("eval: wrote %s", out_path)

    failed = [s for s in scores if not s.deterministic_pass]
    if failed:
        log.error("eval: %d/%d deterministic FAIL", len(failed), len(scores))
        for s in failed:
            log.error("  ✘ %s — %s", s.question_id, s.error or s.must_mention_misses or "thresholds")
        return 1
    log.info("eval: %d/%d deterministic PASS", len(scores) - len(failed), len(scores))
    return 0


if __name__ == "__main__":
    sys.exit(main())
