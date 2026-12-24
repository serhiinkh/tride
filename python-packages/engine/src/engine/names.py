"""File and folder names are printed on one line in what agents read. A name
with a line break could pass for text written by Tride itself."""

from __future__ import annotations

import re

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def has_control_chars(name: str) -> bool:
    return _CONTROL_CHARS.search(name) is not None


def single_line(name: str) -> str:
    """The name with line breaks and other control characters turned into spaces,
    for names Tride receives and should not refuse."""
    return _CONTROL_CHARS.sub(" ", name)
