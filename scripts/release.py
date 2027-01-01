"""Checks a version number and says what the Release workflow has to publish.

A release candidate is built from the newest main. A release takes the images and the commit of
its last candidate, so it is exactly what was tested. Without a candidate, it is built from the
newest main too. A published version never changes.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from typing import NamedTuple

from setup_gcp import IMAGE_SOURCES, source_tag

# The cloud uses Cloud SQL, so only the trial on one computer needs this image.
POSTGRES_SOURCES = ("infra/postgres",)

NUMBER = r"(0|[1-9]\d*)"
VERSION = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:-rc\.([1-9]\d*))?")


class Version(NamedTuple):
    number: tuple[int, int, int]
    candidate: int | None

    def __str__(self) -> str:
        text = ".".join(map(str, self.number))
        return text if self.candidate is None else f"{text}-rc.{self.candidate}"


def parse(text: str) -> Version | None:
    found = VERSION.fullmatch(text)
    if not found:
        return None
    major, minor, patch, candidate = found.groups()
    return Version((int(major), int(minor), int(patch)), int(candidate) if candidate else None)


def check(wanted: str, tags: list[str]) -> tuple[Version, Version | None, Version | None]:
    """The version, the candidate it is made from if there is one, and the release before it."""
    version = parse(wanted)
    if version is None:
        raise SystemExit(f"{wanted!r} is not a version. Use for example 0.2.0 or 0.2.0-rc.1.")
    published = {found for tag in tags if (found := parse(tag.removeprefix("v")))}
    if version in published:
        raise SystemExit(f"{version} is already published. A published version never changes.")
    last = max((other for other in published if other.candidate is None), default=None)
    if last and version.number <= last.number:
        raise SystemExit(f"{version} is not newer than the last release {last}.")
    candidates = [other for other in published if other.number == version.number]
    tested = max(candidates, key=lambda other: other.candidate or 0, default=None)
    if version.candidate is None:
        return version, tested, last
    if tested and version.candidate <= (tested.candidate or 0):
        raise SystemExit(f"{version} is not newer than the last candidate {tested}.")
    return version, None, last


def run(*command: str) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()


def require_passed_ci(commit: str) -> None:
    fields = ["--workflow", "ci.yml", "--commit", commit, "--json", "conclusion"]
    runs = json.loads(run("gh", "run", "list", *fields))
    if not any(found["conclusion"] == "success" for found in runs):
        raise SystemExit(
            f"The CI checks of {commit[:7]} have not passed. Wait for them or run them."
        )


def main() -> None:
    if os.environ["GITHUB_REF"] != "refs/heads/main":
        raise SystemExit("Run this workflow from the main branch.")
    version, tested, last = check(
        os.environ["VERSION"].strip(), run("git", "tag", "--list", "v*").splitlines()
    )
    if tested:
        commit = run("git", "rev-parse", f"v{tested}^{{commit}}")
        images = []
        missing = run("git", "rev-list", "--count", f"{commit}..HEAD")
        if missing != "0":
            print(f"::warning::{version} is {tested}. Changes on main since then: {missing}.")
    else:
        commit = run("git", "rev-parse", "HEAD")
        require_passed_ci(commit)
        # `make gcp` calculates the same tags, so it finds the images of its source code.
        images = [
            {"app": app, "tag": source_tag(app), "file": f"apps/{app}/Dockerfile"}
            for app in IMAGE_SOURCES
        ]
        postgres = source_tag("postgres", POSTGRES_SOURCES)
        images.append({"app": "postgres", "tag": postgres, "file": "infra/postgres/Dockerfile"})
    outputs = {
        "version": version,
        "commit": commit,
        "tested": tested or "",
        "previous": last or "",
        "images": json.dumps(images),
    }
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
        file.writelines(f"{name}={value}\n" for name, value in outputs.items())
    source = f"the images of {tested}" if tested else "new images"
    print(f"Publishing {version} from {commit[:7]} with {source}.")


if __name__ == "__main__":
    sys.exit(main())
