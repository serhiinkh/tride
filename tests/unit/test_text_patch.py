from __future__ import annotations

import pytest

from api.text_patch import PatchApplyError, apply_unified_diff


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
