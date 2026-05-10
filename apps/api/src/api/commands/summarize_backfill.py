"""Backfill: generate summary + label for completed StoreFiles.

Usage:
    # all files missing a summary (never-attempted + previously failed)
    uv run --package api python -m api.commands.summarize_backfill --all

    # only files where summarization was attempted and FAILED — useful
    # after the parser becomes more tolerant or the LLM model changes
    uv run --package api python -m api.commands.summarize_backfill --all --retry-failed

    # re-summarize EVERY completed file, overwriting existing summaries
    uv run --package api python -m api.commands.summarize_backfill --all --force

    # restrict any of the above to a single project
    uv run --package api python -m api.commands.summarize_backfill --project-id <uuid>

The worker handles new ingestions automatically; this CLI exists for
backfills (after migrations / prompt changes / model swaps).
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from uuid import UUID

from engine.db import get_sessionmaker
from engine.repositories import StoreFileRepository
from engine.services import SummarizationService

# Be polite to the LLM API — back off slightly between calls so a 60-file
# backfill doesn't trip rate limits on free-tier Gemini.
SLEEP_BETWEEN_CALLS_S = 0.25


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def main() -> int:
    _setup_logging()
    parser = argparse.ArgumentParser(
        description="Backfill summary + label on existing completed files."
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="Scan every project.")
    group.add_argument(
        "--project-id", type=UUID, help="Limit to one project (UUID)."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--force",
        action="store_true",
        help=(
            "Re-summarize files that ALREADY have a summary. Use after "
            "the summary prompt changes to refresh prior runs."
        ),
    )
    mode_group.add_argument(
        "--retry-failed",
        action="store_true",
        help=(
            "Only retry files where summarization was attempted and "
            "FAILED (summary_error is set). Use after the parser "
            "becomes more tolerant or the LLM model changes."
        ),
    )
    args = parser.parse_args()

    sessionmaker = get_sessionmaker()

    # Snapshot the work list in a short read-only transaction; processing
    # opens a fresh session per file so a long run doesn't hold one open.
    project_filter = args.project_id if not args.all else None
    with sessionmaker() as session:
        repo = StoreFileRepository(session)
        if args.force:
            targets = repo.list_completed(project_id=project_filter)
        elif args.retry_failed:
            targets = repo.list_summary_failed(project_id=project_filter)
        else:
            targets = repo.list_completed_without_summary(project_id=project_filter)
        target_ids = [sf.id for sf in targets]

    total = len(target_ids)
    if total == 0:
        if args.force:
            msg = "Nothing to backfill — no completed files in scope."
        elif args.retry_failed:
            msg = "Nothing to retry — no files have a recorded summary_error."
        else:
            msg = "Nothing to backfill — every completed file already has a summary."
        print(msg)
        return 0

    if args.force:
        label = "Re-summarizing"
    elif args.retry_failed:
        label = "Retrying failed summarization for"
    else:
        label = "Backfilling summary + label for"
    print(f"{label} {total} file(s)…")
    ok = 0
    failed = 0
    for i, sf_id in enumerate(target_ids, start=1):
        print(f"[{i}/{total}] {sf_id}…", end=" ", flush=True)
        try:
            with sessionmaker() as session:
                SummarizationService(session).summarize_store_file(
                    sf_id, force=args.force
                )
            ok += 1
            print("ok")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"FAILED: {e}")
        time.sleep(SLEEP_BETWEEN_CALLS_S)

    print(f"\nDone — {ok} succeeded, {failed} failed (out of {total}).")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
