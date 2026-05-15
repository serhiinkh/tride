from __future__ import annotations

import re

PROJECT_SLUG_PATTERN = r"^[a-z0-9](?:[a-z0-9-]{1,62}[a-z0-9])$"
PROJECT_SLUG_RE = re.compile(PROJECT_SLUG_PATTERN)


def slugify_project_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    slug = re.sub(r"-+", "-", slug)
    if len(slug) < 3:
        slug = f"project-{slug}" if slug else "project"
    return slug[:64].strip("-")


def is_valid_project_slug(slug: str) -> bool:
    return bool(PROJECT_SLUG_RE.fullmatch(slug))
