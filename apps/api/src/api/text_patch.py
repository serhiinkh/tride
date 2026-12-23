from __future__ import annotations

import difflib
import re


_NO_NEWLINE = "\\ No newline at end of file"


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
