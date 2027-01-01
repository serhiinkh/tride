"""Turns Jira's document format (ADF) into Markdown."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

_MARKS = {"strong": "**", "em": "_", "strike": "~~"}


def to_markdown(document: Any) -> str:
    """Pictures and unknown parts are left out. Text inside unknown parts is kept."""
    if isinstance(document, str):
        return document.strip()
    if not isinstance(document, dict):
        return ""
    return _blocks(document)


def _children(node: dict[str, Any]) -> list[dict[str, Any]]:
    return [child for child in node.get("content") or [] if isinstance(child, dict)]


def _blocks(node: dict[str, Any], separator: str = "\n\n") -> str:
    parts: list[str] = []
    line = ""
    for child in _children(node):
        inline = _inline(child)
        if inline is not None:
            line += inline
            continue
        if line.strip():
            parts.append(line.strip())
        line = ""
        if block := _block(child):
            parts.append(block)
    if line.strip():
        parts.append(line.strip())
    return separator.join(parts)


def _block(node: dict[str, Any]) -> str:
    kind = node.get("type")
    attrs = node.get("attrs") or {}
    if kind == "heading":
        text = _blocks(node)
        return f"{'#' * min(max(int(attrs.get('level') or 1), 1), 6)} {text}" if text else ""
    if kind == "codeBlock":
        text = "".join(str(child.get("text") or "") for child in _children(node))
        return f"```{attrs.get('language') or ''}\n{text}\n```" if text else ""
    if kind == "rule":
        return "---"
    if kind == "blockquote":
        return "\n".join(f"> {line}".rstrip() for line in _blocks(node).splitlines())
    if kind in ("bulletList", "orderedList", "taskList", "decisionList"):
        return _list(node)
    if kind == "table":
        return _table(node)
    if kind in ("blockCard", "embedCard"):
        return str(attrs.get("url") or "")
    if kind == "expand" and attrs.get("title"):
        return f"**{attrs['title']}**\n\n{_blocks(node)}".strip()
    return _blocks(node)


def _list(node: dict[str, Any]) -> str:
    lines = []
    first = (node.get("attrs") or {}).get("order")
    number = first if isinstance(first, int) else 1
    for item in _children(node):
        text = _block(item)
        if item.get("type") in ("taskList", "decisionList"):
            lines.append("\n".join(f"  {line}" for line in text.splitlines()))
            continue
        mark = "-"
        if node.get("type") == "orderedList":
            mark = f"{number}."
            number += 1
        elif item.get("type") == "taskItem":
            done = (item.get("attrs") or {}).get("state") == "DONE"
            mark = "- [x]" if done else "- [ ]"
        if text:
            head, *rest = text.splitlines()
            lines.append(
                "\n".join([f"{mark} {head}", *(f"   {line}" if line else "" for line in rest)])
            )
    return "\n".join(lines)


def _table(node: dict[str, Any]) -> str:
    rows = [
        [" ".join(_blocks(cell, " ").split()).replace("|", "\\|") for cell in _children(row)]
        for row in _children(node)
    ]
    rows = [row for row in rows if row]
    if not rows:
        return ""
    width = max(map(len, rows))
    lines = [f"| {' | '.join(row + [''] * (width - len(row)))} |" for row in rows]
    return "\n".join([lines[0], f"|{' --- |' * width}", *lines[1:]])


def _inline(node: dict[str, Any]) -> str | None:
    """None for a block."""
    kind = node.get("type")
    attrs = node.get("attrs") or {}
    if kind == "text":
        return _marked(str(node.get("text") or ""), node.get("marks") or [])
    if kind == "hardBreak":
        return "\n"
    if kind in ("mention", "status"):
        return str(attrs.get("text") or "")
    if kind == "emoji":
        return str(attrs.get("text") or attrs.get("shortName") or "")
    if kind == "inlineCard":
        return str(attrs.get("url") or "")
    if kind == "date":
        try:
            moment = datetime.fromtimestamp(int(attrs["timestamp"]) / 1000, tz=timezone.utc)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            return ""
        return moment.date().isoformat()
    return None


def _marked(text: str, marks: list[dict[str, Any]]) -> str:
    kinds = {mark.get("type"): mark.get("attrs") or {} for mark in marks}
    core = text.strip()
    if not core:
        return text
    if "code" in kinds:
        marked = f"`{core}`"
    else:
        marked = core
        for kind, sign in _MARKS.items():
            if kind in kinds:
                marked = f"{sign}{marked}{sign}"
    url = kinds.get("link", {}).get("href")
    if url and url != core:
        marked = f"[{marked}]({url})"
    start = text.index(core)
    return f"{text[:start]}{marked}{text[start + len(core) :]}"
