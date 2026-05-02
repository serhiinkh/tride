"""Compile our small JSON filter DSL into SQLAlchemy expressions.

DSL examples:
    {"eq":  {"key": "category", "value": "docs"}}
    {"in":  {"key": "lang", "value": ["en", "es"]}}
    {"gte": {"key": "year", "value": 2024}}
    {"and": [<expr>, <expr>, ...]}
    {"or":  [<expr>, <expr>, ...]}
    {"not": <expr>}

Operates on a JSONB column. We index into it with `column[key].astext` for
strings, and cast to numeric for gt/gte/lt/lte.
"""

from typing import Any

from sqlalchemy import and_, cast, not_, or_
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import ColumnElement
from sqlalchemy.types import Float, String


_LEAF_OPS = {"eq", "ne", "in", "nin", "gt", "gte", "lt", "lte"}


def compile_filter(expr: dict[str, Any], column) -> ColumnElement[bool]:
    if not isinstance(expr, dict) or len(expr) != 1:
        raise ValueError(f"filter node must be a single-key dict, got: {expr!r}")
    op, payload = next(iter(expr.items()))

    if op == "and":
        if not isinstance(payload, list) or not payload:
            raise ValueError("`and` requires a non-empty list")
        return and_(*[compile_filter(e, column) for e in payload])
    if op == "or":
        if not isinstance(payload, list) or not payload:
            raise ValueError("`or` requires a non-empty list")
        return or_(*[compile_filter(e, column) for e in payload])
    if op == "not":
        return not_(compile_filter(payload, column))

    if op not in _LEAF_OPS:
        raise ValueError(f"unknown filter op: {op!r}")
    if not isinstance(payload, dict) or "key" not in payload or "value" not in payload:
        raise ValueError(f"`{op}` payload must have `key` and `value`")

    key, value = payload["key"], payload["value"]
    text_col = column[key].astext

    if op == "eq":
        return text_col == _stringify(value)
    if op == "ne":
        return text_col != _stringify(value)
    if op == "in":
        if not isinstance(value, list):
            raise ValueError("`in` value must be a list")
        return text_col.in_([_stringify(v) for v in value])
    if op == "nin":
        if not isinstance(value, list):
            raise ValueError("`nin` value must be a list")
        return text_col.notin_([_stringify(v) for v in value])

    # numeric comparisons
    if not isinstance(value, (int, float)):
        raise ValueError(f"`{op}` requires a numeric value")
    num_col = cast(text_col, Float)
    if op == "gt":
        return num_col > value
    if op == "gte":
        return num_col >= value
    if op == "lt":
        return num_col < value
    if op == "lte":
        return num_col <= value

    raise AssertionError("unreachable")


def _stringify(value: Any) -> str:
    # JSONB ->> always yields text; coerce primitives to their string form.
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


__all__ = ["compile_filter"]
