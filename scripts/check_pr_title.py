"""Validate the Conventional Commit subject used as a pull request title."""

from __future__ import annotations

import argparse
import os
import re

TYPES = (
    "feat",
    "fix",
    "docs",
    "style",
    "refactor",
    "perf",
    "test",
    "build",
    "ci",
    "chore",
    "revert",
)
TITLE_PATTERN = re.compile(
    rf"(?:{'|'.join(TYPES)})(?:\([a-z0-9][a-z0-9._/-]*\))?!?: \S(?:[^\r\n]*\S)?"
)


def is_valid_title(title: str) -> bool:
    return "\n" not in title and "\r" not in title and TITLE_PATTERN.fullmatch(title) is not None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("title", nargs="?", default=os.environ.get("PR_TITLE"))
    args = parser.parse_args()
    if args.title is None:
        parser.error("provide a title argument or set PR_TITLE")
    if not is_valid_title(args.title):
        print("Use <type>(<optional-scope>): <description>, for example:")
        print("  fix(web): hide duplicate project action")
        print(f"Allowed types: {', '.join(TYPES)}")
        print("Use a lowercase scope and a non-empty, single-line description.")
        return 1
    print("PR title follows Conventional Commits.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
