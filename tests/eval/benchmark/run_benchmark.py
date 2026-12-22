"""Chat engine benchmark on a synthetic corpus.

Runs fixed conversations through the real chat service, in-process, against
the local database and the configured model. Records for every turn: the
actions taken, the answer, whether it contains the expected facts, timing and
model usage. Compares chat engines over repeated runs, because single runs of
hosted models vary widely in latency.

Commands (run from the repository root, with Postgres, the parser and a
worker running, `make up` + `make worker`):

    uv run --package api python tests/eval/benchmark/run_benchmark.py seed
    uv run --package api python tests/eval/benchmark/run_benchmark.py run \\
        --engines loop,decision --repeats 3
    uv run --package api python tests/eval/benchmark/run_benchmark.py report RESULTS.json

`seed` creates the project "Chat benchmark" (slug `chat-benchmark`), owned by
the first admin, with the corpus folders and documents, and waits for
ingestion. Run it from the repository root used by the parser, because local
file storage is a relative path. Everything in the corpus is fictional.

Variants: `loop` (research for every message) and `decision` (routing with
gemini-decision-2 first, which needs a Gemini API key). The fixed-route engine
compared in the first runs was removed after that comparison.

Each `run` creates new chats in that project and makes real model requests,
about 1 USD per engine at three repeats with Gemini.
Results are written to tests/eval/benchmark/results-<timestamp>.json.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import yaml
from sqlalchemy import text

from api.services.chat_service import ChatService
from api.services.file_service import FileService
from api.services.folder_service import FolderService
from api.services.project_service import ProjectService
from engine.config import get_settings
from engine.db import get_sessionmaker
from engine.providers.decisions import get_decision_provider
from engine.services import Actor

HERE = Path(__file__).parent
CORPUS = HERE / "corpus"
QUESTIONS = HERE / "questions.yaml"
SLUG = "chat-benchmark"
_CITATION = re.compile(r"\[\d+\]")

# Engine variants: name -> environment for that run.
ENGINES = {
    "loop": {"CHAT_DECISION_MODEL": "off"},
    "decision": {"CHAT_DECISION_MODEL": "gemini-decision-2"},
}


def seed(timeout_s: int) -> None:
    with get_sessionmaker()() as session:
        if _project(session) is not None:
            print(f"project {SLUG!r} already exists")
        else:
            owner = session.execute(
                text("select id from users where is_admin order by created_at limit 1")
            ).scalar_one()
            project = ProjectService(session).create(
                owner_user_id=owner,
                name="Chat benchmark",
                slug=SLUG,
                description="Synthetic corpus for chat engine benchmarks. All content is fictional.",
            )
            for folder_dir in sorted(p for p in CORPUS.iterdir() if p.is_dir()):
                folder = FolderService(session).create(
                    project_id=project.id, parent_folder_id=None, name=folder_dir.name
                )
                for doc in sorted(folder_dir.glob("*.md")):
                    FileService(session).upload(
                        project_id=project.id,
                        filename=doc.name,
                        mime_type="text/markdown",
                        data=doc.read_bytes(),
                        actor=Actor.web(project.created_by_user_id),
                        folder_id=folder.id,
                    )
            print(f"created {SLUG!r} with {len(list(CORPUS.rglob('*.md')))} documents")
        project_id = _project(session)[0]
    _wait_for_ingestion(project_id, timeout_s)


def _wait_for_ingestion(project_id: UUID, timeout_s: int) -> None:
    deadline = time.monotonic() + timeout_s
    while True:
        with get_sessionmaker()() as session:
            counts = dict(
                session.execute(
                    text(
                        "select sf.status, count(*) from store_files sf join files f "
                        "on f.id = sf.file_id where f.project_id = :p and f.archived_at is null "
                        "group by sf.status"
                    ),
                    {"p": project_id},
                ).all()
            )
        print("ingestion:", counts)
        if counts.get("failed"):
            sys.exit(
                "some documents failed to ingest. Is the parser reading this checkout's storage?"
            )
        if set(counts) == {"completed"}:
            return
        if time.monotonic() > deadline:
            sys.exit("timed out waiting for ingestion. Is the worker running?")
        time.sleep(5)


def run(engines: list[str], repeats: int, only: set[str] | None) -> Path:
    conversations = yaml.safe_load(QUESTIONS.read_text())
    if only:
        conversations = [c for c in conversations if c["id"] in only]
    results: list[dict[str, Any]] = []
    for repeat in range(1, repeats + 1):
        for engine in engines:
            os.environ.update(ENGINES[engine])
            get_settings.cache_clear()
            get_decision_provider.cache_clear()
            with get_sessionmaker()() as session:
                project = _project(session)
                if project is None:
                    sys.exit(f"project {SLUG!r} not found. Run `seed` first.")
                project_id, owner = project
                service = ChatService(session)
                for conversation in conversations:
                    chat = service.create(
                        project_id=project_id,
                        user_id=owner,
                        title=f"benchmark {engine} {repeat}: {conversation['id']}",
                    )
                    for index, turn in enumerate(conversation["turns"]):
                        record = _run_turn(session, service, project_id, owner, chat.id, turn)
                        record.update(
                            engine=engine,
                            repeat=repeat,
                            conversation=conversation["id"],
                            category=conversation["category"],
                            turn=index,
                        )
                        results.append(record)
                        status = "pass" if record["passed"] else "FAIL"
                        print(
                            f"{engine:8} r{repeat} {conversation['id']:22} t{index} {status} "
                            f"{len(record['tools'])} tools {record['total_s']:5.1f}s"
                        )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = HERE / f"results-{stamp}.json"
    out.write_text(json.dumps(results, indent=2, default=str))
    print(f"wrote {out}")
    return out


def _run_turn(session, service, project_id, owner, chat_id, turn) -> dict[str, Any]:
    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    first_token: float | None = None
    tools: list[dict[str, Any]] = []
    answer = ""
    error = None
    for event in service.send_message_stream(
        project_id=project_id,
        chat_id=chat_id,
        requester_user_id=owner,
        content=turn["question"],
        request_id=uuid4(),
    ):
        if event.event == "tool_call":
            tools.append({"name": event.data["name"], "arguments": event.data.get("arguments")})
        elif event.event == "token" and first_token is None:
            first_token = time.monotonic() - t0
        elif event.event == "assistant":
            answer = event.data["content"] or ""
        elif event.event == "error":
            error = event.data.get("message")
    total = time.monotonic() - t0
    usage = session.execute(
        text(
            "select operation, count(*), coalesce(sum(input_tokens), 0), "
            "coalesce(sum(output_tokens), 0), coalesce(sum(estimated_cost_usd), 0) "
            "from model_usage where project_id = :p and started_at >= :t group by operation"
        ),
        {"p": project_id, "t": started},
    ).all()
    checks = _check(turn, answer, tools, error)
    return {
        "question": turn["question"],
        "answer": answer,
        "error": error,
        "tools": tools,
        "checks": checks,
        "passed": all(checks.values()),
        "first_token_s": round(first_token, 2) if first_token is not None else None,
        "total_s": round(total, 2),
        "cost_usd": float(sum(row[4] for row in usage)),
        "usage": {
            row[0]: {
                "requests": row[1],
                "input_tokens": int(row[2]),
                "output_tokens": int(row[3]),
                "cost_usd": float(row[4]),
            }
            for row in usage
        },
    }


def _check(turn: dict, answer: str, tools: list, error: str | None) -> dict[str, bool]:
    lowered = answer.casefold()
    checks: dict[str, bool] = {"answered": error is None and bool(answer.strip())}
    for item in turn.get("must_include", []):
        checks[f"includes {item}"] = any(
            option.strip().casefold() in lowered for option in item.split("|")
        )
    if turn.get("no_retrieval"):
        checks["no retrieval"] = not tools
    if turn.get("expect_uncited"):
        checks["uncited"] = not _CITATION.search(answer)
    return checks


def report(path: Path) -> None:
    results = json.loads(path.read_text())
    engines = list(dict.fromkeys(r["engine"] for r in results))
    print(f"{len(results)} turns from {path.name}\n")
    print(f"{'engine':8} {'pass':>9} {'tools':>6} {'answer s':>9} {'cost/turn':>10}")
    for engine in engines:
        rows = [r for r in results if r["engine"] == engine]
        passed = sum(r["passed"] for r in rows)
        print(
            f"{engine:8} {passed:>4}/{len(rows):<4} "
            f"{statistics.mean(len(r['tools']) for r in rows):>6.2f} "
            f"{statistics.median(r['total_s'] for r in rows):>9.1f} "
            f"{statistics.mean(r['cost_usd'] for r in rows):>10.4f}"
        )
    print("\nPer turn: passes, median tools, median seconds, mean cost")
    turns: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for r in results:
        turns[(r["conversation"], r["turn"], r["question"])][r["engine"]].append(r)
    for (conversation, index, question), by_engine in turns.items():
        cells = []
        for engine in engines:
            rows = by_engine.get(engine, [])
            if not rows:
                cells.append(f"{engine}: -")
                continue
            cells.append(
                f"{engine}: {sum(r['passed'] for r in rows)}/{len(rows)} "
                f"{statistics.median(len(r['tools']) for r in rows):.0f}t "
                f"{statistics.median(r['total_s'] for r in rows):.1f}s "
                f"${statistics.mean(r['cost_usd'] for r in rows):.4f}"
            )
        print(f"{conversation}#{index} {question[:40]:40} | " + " | ".join(cells))
    failures = [r for r in results if not r["passed"]]
    if failures:
        print("\nFailed checks:")
        for r in failures:
            failed = [name for name, ok in r["checks"].items() if not ok]
            print(
                f"  {r['engine']} r{r['repeat']} {r['conversation']}#{r['turn']}: {', '.join(failed)}"
            )


def _project(session) -> tuple[UUID, UUID] | None:
    return session.execute(
        text(
            "select p.id, pm.user_id from projects p join project_members pm "
            "on pm.project_id = p.id and pm.role = 'owner' where p.slug = :s"
        ),
        {"s": SLUG},
    ).first()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    seed_cmd = sub.add_parser("seed", help="create the benchmark project and ingest the corpus")
    seed_cmd.add_argument("--timeout", type=int, default=900)
    run_cmd = sub.add_parser("run", help="run the conversations")
    run_cmd.add_argument(
        "--engines", default="loop,decision", help=f"comma-separated: {', '.join(ENGINES)}"
    )
    run_cmd.add_argument("--repeats", type=int, default=3)
    run_cmd.add_argument("--only", help="comma-separated conversation ids")
    report_cmd = sub.add_parser("report", help="summarize a results file")
    report_cmd.add_argument("results", type=Path)
    args = parser.parse_args()
    if args.command == "seed":
        seed(args.timeout)
    elif args.command == "run":
        out = run(
            [e.strip() for e in args.engines.split(",") if e.strip()],
            args.repeats,
            set(args.only.split(",")) if args.only else None,
        )
        report(out)
    else:
        report(args.results)


if __name__ == "__main__":
    main()
