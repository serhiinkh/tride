from __future__ import annotations

import difflib
import re


_NO_NEWLINE = "\\ No newline at end of file"


_Edit = tuple[int, int, list[str]]


class PatchApplyError(ValueError):
    pass


_HUNK_RE = re.compile(
    r"^@@ -(?P<old_start>\d+)(?:,(?P<old_count>\d+))? "
    r"\+(?P<new_start>\d+)(?:,(?P<new_count>\d+))? @@"
)


def apply_unified_diff(original: str, patch: str) -> str:
    original_lines = _split_lines(original)
    patch_lines = _split_lines(patch)
    result: list[str] = []
    original_index = 0
    patch_index = 0
    hunks_applied = 0

    while patch_index < len(patch_lines):
        line = patch_lines[patch_index]
        if _is_header_line(line):
            patch_index += 1
            continue
        match = _HUNK_RE.match(line)
        if match is None:
            raise PatchApplyError(f"unexpected patch line: {line.rstrip()}")

        old_start = int(match.group("old_start"))
        # With no old lines, the number names the line before the added text.
        hunk_original_index = old_start if match.group("old_count") == "0" else old_start - 1
        if hunk_original_index < original_index:
            raise PatchApplyError("patch hunks overlap or are out of order")
        result.extend(original_lines[original_index:hunk_original_index])
        original_index = hunk_original_index
        patch_index += 1
        hunks_applied += 1

        while patch_index < len(patch_lines):
            hunk_line = patch_lines[patch_index]
            if _HUNK_RE.match(hunk_line):
                break
            if _is_no_newline_marker(hunk_line):
                if patch_lines[patch_index - 1].startswith("+") and result:
                    result[-1] = result[-1].removesuffix("\n").removesuffix("\r")
                patch_index += 1
                continue
            if not hunk_line:
                raise PatchApplyError("empty patch line")
            kind = hunk_line[0]
            value = hunk_line[1:]
            if kind == " ":
                _expect_original_line(original_lines, original_index, value)
                result.append(original_lines[original_index])
                original_index += 1
            elif kind == "-":
                _expect_original_line(original_lines, original_index, value)
                original_index += 1
            elif kind == "+":
                result.append(value)
            else:
                raise PatchApplyError(f"unexpected hunk line: {hunk_line.rstrip()}")
            patch_index += 1

    if hunks_applied == 0:
        raise PatchApplyError("patch contains no hunks")
    result.extend(original_lines[original_index:])
    return "".join(result)


def merge_changes(base: str, current: str, updated: str) -> tuple[str, bool]:
    """Combine two edits of `base`, as git does when it merges.

    Neighbouring lines may change on both sides, because their order stays clear and
    a person sees the result before it is saved. The same edit on both sides counts
    once. The second value is True when both sides changed the same lines. The text
    then has the version of `updated` there, which a person must confirm."""
    if base == current:
        return updated, False
    base_lines = _split_lines(base)
    ours = _edits(base_lines, _split_lines(current))
    all_theirs = _edits(base_lines, _split_lines(updated))
    theirs = [edit for edit in all_theirs if edit not in ours]

    # Edits that collide are settled together, over all lines that any of them covers.
    chosen: list[_Edit] = []
    conflict = False
    waiting = sorted([*ours, *theirs], key=lambda edit: edit[:2])
    while waiting:
        group = [waiting.pop(0)]
        while more := [edit for edit in waiting if any(_collide(edit, member) for member in group)]:
            group.extend(more)
            waiting = [edit for edit in waiting if edit not in more]
        if len(group) == 1:
            chosen.extend(group)
            continue
        start = min(edit[0] for edit in group)
        end = max(edit[1] for edit in group)
        ours_text = _lines_with(base_lines, start, end, [e for e in group if e in ours])
        theirs_text = _lines_with(base_lines, start, end, [e for e in group if e not in ours])
        conflict = conflict or ours_text != theirs_text
        chosen.append((start, end, theirs_text))

    merged = _lines_with(base_lines, 0, len(base_lines), sorted(chosen, key=lambda e: e[:2]))
    # One side ended the file without a line end and the other added text after it.
    merged = [line if line.endswith("\n") else f"{line}\n" for line in merged[:-1]] + merged[-1:]
    return "".join(merged), conflict


def _lines_with(base: list[str], start: int, end: int, edits: list[_Edit]) -> list[str]:
    """Lines `start` to `end` of `base` after the sorted `edits` inside them."""
    lines: list[str] = []
    for edit_start, edit_end, new_lines in edits:
        lines.extend(base[start:edit_start])
        lines.extend(new_lines)
        start = edit_end
    lines.extend(base[start:end])
    return lines


def make_unified_diff(old: str, new: str, filename: str) -> str:
    """The patch that turns `old` into `new`. Empty when they are the same."""
    diff = difflib.unified_diff(
        _split_lines(old),
        _split_lines(new),
        fromfile=f"a/{filename}",
        tofile=f"b/{filename}",
        n=3,
    )
    # A last line without a line end needs a marker, or it joins the next one.
    return "".join(line if line.endswith("\n") else f"{line}\n{_NO_NEWLINE}\n" for line in diff)


def changed_text(patch: str) -> tuple[str, str]:
    """The removed and the added text, without diff marks. Parts from different places
    are separated by an empty line. Patches for files that Tride cannot read as text are
    never checked, so this also accepts one without line numbers."""
    lines = _split_lines(patch)
    in_hunk = not any(line.startswith("@@") for line in lines)
    parts: dict[str, list[list[str]]] = {"-": [], "+": []}
    open_part = {"-": False, "+": False}
    for line in lines:
        kind = line[0]
        if line.startswith("@@"):
            in_hunk = True
        elif in_hunk and kind in parts and not line.startswith(("--- a/", "+++ b/")):
            if not open_part[kind]:
                parts[kind].append([])
                open_part[kind] = True
            parts[kind][-1].append(line[1:].rstrip("\r\n"))
            continue
        elif _is_no_newline_marker(line):
            continue
        open_part = {"-": False, "+": False}
    old, new = ("\n\n".join("\n".join(part) for part in parts[k]).strip() for k in "-+")
    return old, new


def patch_line_counts(patch: str) -> tuple[int, int]:
    """Lines added and removed."""
    added = removed = 0
    in_hunk = False
    for line in _split_lines(patch):
        if _HUNK_RE.match(line):
            in_hunk = True
        elif in_hunk:
            added += line.startswith("+")
            removed += line.startswith("-")
    return added, removed


def _edits(old: list[str], new: list[str]) -> list[_Edit]:
    """What replaces which lines of `old`: start, end and the new lines."""
    # The shortcut for popular lines finds coarser edits. Very long files need its speed.
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=len(old) > 10_000)
    return [
        (old_start, old_end, new[new_start:new_end])
        for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes()
        if tag != "equal"
    ]


def _collide(left: _Edit, right: _Edit) -> bool:
    (left_start, left_end, _), (right_start, right_end, _) = left, right
    if left_start == left_end and right_start == right_end:
        return left_start == right_start
    return max(left_start, right_start) < min(left_end, right_end) or (
        # Text added in the middle of lines that the other side replaced.
        left_start < right_start == right_end < left_end
        or right_start < left_start == left_end < right_end
    )


def _split_lines(text: str) -> list[str]:
    """Only `\\n` ends a line, as in git. `str.splitlines` also splits at form feeds
    and other characters, which would shift line numbers."""
    return [line for line in re.split(r"(?<=\n)", text) if line]


def _is_header_line(line: str) -> bool:
    return (
        line.startswith("--- ")
        or line.startswith("+++ ")
        or line.startswith("diff --git ")
        or line.startswith("index ")
    )


def _is_no_newline_marker(line: str) -> bool:
    return line.startswith(_NO_NEWLINE)


def _expect_original_line(
    original_lines: list[str],
    original_index: int,
    expected: str,
) -> None:
    if original_index >= len(original_lines):
        raise PatchApplyError("patch hunk extends beyond end of file")
    actual = original_lines[original_index]
    if actual == expected:
        return
    if actual.rstrip("\r\n") == expected.rstrip("\r\n"):
        return
    raise PatchApplyError(
        f"patch context mismatch at line {original_index + 1}: "
        f"expected {expected.rstrip()!r}, found {actual.rstrip()!r}"
    )
