"""The sections of a document, each about one thing. The graph connects them.

Chunks are made for search: one can hold several short sections, and a long section has several
chunks. Markdown and text files are therefore split at their own titles. Other files have no
such titles any more, so there each chunk is a section.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote
from uuid import UUID

from engine.ingestion.docling_pipeline import (
    PLAIN_TEXT_EXTENSIONS,
    _markdown_sections,
    _subsections,
)

# Longer sections, such as a transcript without titles, are cut into parts.
_PART_CHARS = 2000
# With the title. "Refund limit" and "30 days" together say something.
_MIN_CHARS = 10
_TITLE_CHARS = 300

_LINK_TARGET = re.compile(r"\]\(<?([^)\s>]+)>?[^)]*\)")
_FILE_NAME = re.compile(
    r"[^\s/\\()\[\]<>\"'`|*:,;#?]+\.(?:md|txt|pdf|docx?|pptx?|xlsx?|csv|html?|json|ya?ml)\b", re.I
)
# Such as PROJ-12 or D-067.
_KEY = re.compile(r"\b[A-Z][A-Z0-9]{0,9}-\d{1,6}\b")


@dataclass(frozen=True)
class Section:
    key: str  # Stays the same when only the text changes.
    title: str
    text: str
    chunk_ids: tuple[UUID, ...]
    # How other texts can call it, and what this text calls others. All lowercase.
    names: tuple[str, ...]
    mentions: tuple[str, ...]


def has_own_titles(filename: str) -> bool:
    return Path(filename).suffix.lower() in PLAIN_TEXT_EXTENSIONS


def split_markdown(filename: str, text: str, chunks: list[tuple[UUID, str]]) -> list[Section]:
    lines_of = [(chunk_id, {line.strip() for line in c.splitlines()}) for chunk_id, c in chunks]
    seen: Counter[str] = Counter()
    sections: list[Section] = []
    for prefix, body in _markdown_sections(filename, text):
        for part in _subsections(body):
            deeper = [line for _, line in part.titles]
            headings = {line.strip() for line in [*prefix, *deeper]}
            title = deeper[-1].lstrip("# ").strip() if deeper else prefix[-1]
            path = "\n".join([*prefix, *deeper])
            seen[path] += 1
            for number, piece in enumerate(_pieces(part.text), start=1):
                own = {line.strip() for line in piece.splitlines() if len(line.strip()) >= 15}
                sections.append(
                    _section(
                        filename,
                        key=f"{path}\n{seen[path]}\n{number}",
                        title=title,
                        text=piece,
                        chunk_ids=[
                            chunk_id
                            for chunk_id, lines in lines_of
                            if headings <= lines and own & lines
                        ],
                        # A second title with the same words has another address.
                        named=seen[path] == 1 and number == 1,
                    )
                )
    return [
        section
        for section in sections
        if section.text and len(section.title + section.text) >= _MIN_CHARS
    ]


def split_chunks(filename: str, chunks: list[tuple[UUID, str]]) -> list[Section]:
    seen: Counter[str] = Counter()
    sections = []
    for chunk_id, content in chunks:
        first, _, rest = content.strip().partition("\n")
        title, text = (first, rest) if rest.strip() and len(first) <= 150 else (filename, content)
        seen[title] += 1
        sections.append(
            _section(
                filename,
                key=f"{title}\n{seen[title]}",
                title=title,
                text=text.strip()[: 2 * _PART_CHARS],
                chunk_ids=[chunk_id],
                named=False,
            )
        )
    return [
        section
        for section in sections
        if section.text and len(section.title + section.text) >= _MIN_CHARS
    ]


def _section(
    filename: str, *, key: str, title: str, text: str, chunk_ids: list[UUID], named: bool
) -> Section:
    names = []
    if named:
        names.append(f"{filename.lower()}#{_anchor(title)}")
        if match := _KEY.match(title):
            names.append(match[0].lower())
    mentions = find_mentions(filename, f"{title}\n{text}") - {*names, filename.lower()}
    return Section(
        key, title[:_TITLE_CHARS], text, tuple(chunk_ids), tuple(names), tuple(sorted(mentions))
    )


def _anchor(title: str) -> str:
    """The address of a title, as GitHub and most Markdown tools write it."""
    return re.sub(r"[^\w\- ]", "", title.lower()).strip().replace(" ", "-")


def find_mentions(filename: str, text: str) -> set[str]:
    """File names, addresses of sections and ticket keys in a text, in lowercase."""
    found: set[str] = set()

    def link(match: re.Match[str]) -> str:
        target = unquote(match[1])
        if "://" not in target and not target.startswith("mailto:"):
            path, _, anchor = target.partition("#")
            name = path.rsplit("/", 1)[-1].lower() or filename.lower()
            found.add(f"{name}#{anchor.lower()}" if anchor else name)
        return "] "

    rest = _LINK_TARGET.sub(link, text)
    found |= {name.lower() for name in _FILE_NAME.findall(rest)}
    return found | {key.lower() for key in _KEY.findall(rest)}


def _pieces(text: str) -> Iterable[str]:
    current = ""
    for line in text.splitlines(keepends=True):
        if current and len(current) + len(line) > _PART_CHARS:
            yield current.strip()
            current = ""
        current += line[:_PART_CHARS]
    if current.strip():
        yield current.strip()
