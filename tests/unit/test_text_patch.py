from __future__ import annotations

import pytest

from api.text_patch import (
    PatchApplyError,
    apply_unified_diff,
    changed_text,
    make_unified_diff,
    merge_changes,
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


@pytest.mark.parametrize(
    ("base", "current", "updated", "merged"),
    [
        # Untouched file.
        ("a\nb\n", "a\nb\n", "a\nB\n", "a\nB\n"),
        # Lines moved down by the other edit.
        ("a\nb\nc\n", "new\na\nb\nc\n", "a\nb\nC\n", "new\na\nb\nC\n"),
        # Neighbouring list items.
        ("- a\n- b\n", "- A\n- b\n", "- a\n- B\n", "- A\n- B\n"),
        # Text added right after a replaced line, and right before one.
        ("a\nb\n", "A\nb\n", "a\nx\nb\n", "A\nx\nb\n"),
        ("a\nb\n", "a\nB\n", "a\nx\nb\n", "a\nx\nB\n"),
        # The same edit on both sides counts once.
        ("a\nb\nc\n", "A\nb\nc\n", "A\nb\nC\n", "A\nb\nC\n"),
        # A last line without a line end stays as it is.
        ("a\nb", "A\nb", "a\nB", "A\nB"),
        # Text added after a line that lost its line end.
        ("a\nb\n", "a\nb", "a\nb\nc\n", "a\nb\nc\n"),
    ],
)
def test_merge_changes_combines_both_edits(base, current, updated, merged) -> None:
    assert merge_changes(base, current, updated) == (merged, False)


@pytest.mark.parametrize(
    ("base", "current", "updated", "merged"),
    [
        ("a\nb\nc\n", "a\nX\nc\n", "a\nY\nc\n", "a\nY\nc\n"),
        ("a\nb\nc\n", "a\nc\n", "a\nY\nc\n", "a\nY\nc\n"),
        # Both add text at the same place, so the order is unclear.
        ("a\nb\n", "a\nX\nb\n", "a\nY\nb\n", "a\nY\nb\n"),
        # One adds text inside a section that the other rewrote.
        ("a\nb\nc\nd\n", "a\nX\nd\n", "a\nb\ny\nc\nd\n", "a\nb\ny\nc\nd\n"),
        # Changes of other lines stay, on both sides.
        ("a\n1\nb\n2\nc\n", "A\n1\nX\n2\nc\n", "a\n1\nY\n2\nC\n", "A\n1\nY\n2\nC\n"),
        # One rewrite that covers two separate edits of the other side.
        ("a\nb\nc\nd\n", "X\nd\n", "A\nb\nC\nd\n", "A\nb\nC\nd\n"),
    ],
)
def test_the_updated_text_is_offered_where_both_sides_changed_the_same_lines(
    base, current, updated, merged
) -> None:
    assert merge_changes(base, current, updated) == (merged, True)


@pytest.mark.parametrize(
    ("patch", "old", "new"),
    [
        (
            "--- a/x\n+++ b/x\n@@ -1,3 +1,3 @@\n T\n-30 days\n+60 days\n+in writing\n@@ -9 +9 @@\n-a\n+b\n",
            "30 days\n\na",
            "60 days\nin writing\n\nb",
        ),
        ("@@ -1 +0,0 @@\n-gone\n\\ No newline at end of file\n", "gone", ""),
        # An agent cannot know the line numbers of a PDF.
        ("--- a/c.pdf\n+++ b/c.pdf\n-30 days\n+60 days", "30 days", "60 days"),
        ("just words", "", ""),
    ],
)
def test_changed_text_has_no_diff_marks(patch, old, new) -> None:
    assert changed_text(patch) == (old, new)
