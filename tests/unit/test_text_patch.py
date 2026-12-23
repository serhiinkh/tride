from __future__ import annotations

import pytest

from api.text_patch import (
    PatchApplyError,
    apply_unified_diff,
    make_unified_diff,
    patch_line_counts,
)


def test_apply_unified_diff_replaces_and_adds_lines() -> None:
    original = "alpha\nbeta\ngamma\n"
    patch = """--- a/notes.md
+++ b/notes.md
@@ -1,3 +1,4 @@
 alpha
-beta
+beta updated
+delta
 gamma
"""

    assert apply_unified_diff(original, patch) == "alpha\nbeta updated\ndelta\ngamma\n"


def test_apply_unified_diff_requires_clean_context() -> None:
    original = "alpha\nbeta\ngamma\n"
    patch = """--- a/notes.md
+++ b/notes.md
@@ -1,3 +1,3 @@
 alpha
-missing
+beta updated
 gamma
"""

    with pytest.raises(PatchApplyError, match="context mismatch"):
        apply_unified_diff(original, patch)


def test_apply_unified_diff_rejects_patch_without_hunks() -> None:
    with pytest.raises(PatchApplyError, match="no hunks"):
        apply_unified_diff("alpha\n", "--- a/notes.md\n+++ b/notes.md\n")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("a\nb\n", "a\nc\n"),
        ("a\nb", "a\nc"),
        ("a\nb", "a\nb\nc\n"),
        ("a\nb\n", "a\nb"),
        ("a\r\nb\r\nc\r\n", "a\r\nB\r\nc\r\n"),
        ("a\r\nb", "a\r\nB"),
        ("", "new\ntext"),
        ("one\x0ctwo\u2028three\nend\n", "one\x0ctwo\u2028three\nEND\n"),
        ("- old\n-- x\n", "- new\n-- y\n"),
    ],
)
def test_made_patch_gives_exactly_the_new_text(old: str, new: str) -> None:
    assert apply_unified_diff(old, make_unified_diff(old, new, "notes.md")) == new


def test_line_counts_include_lines_that_look_like_headers() -> None:
    patch = make_unified_diff("a\n-- x\n", "a\n++ y\n++ z\n", "notes.md")

    assert patch_line_counts(patch) == (2, 1)
