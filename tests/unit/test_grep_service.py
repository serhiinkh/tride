from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError

from api.services.grep_service import (
    MAX_MATCHES,
    MAX_PATTERN_CHARS,
    GrepPatternError,
    GrepService,
    _literal,
    _postgres_pattern,
    _shorten,
)


def _row(file_id, chunk_id, line="a line", total=3, position=1):
    return SimpleNamespace(
        file_id=file_id,
        chunk_id=chunk_id,
        page_no=None,
        excerpt=line,
        position=position,
        length=len(line),
        total=total,
        total_files=2,
    )


@pytest.fixture
def grep(monkeypatch):
    service = GrepService(SimpleNamespace(rollback=lambda: calls.append("rollback")))
    calls: list = []
    answer = SimpleNamespace(rows=[], error=None)

    def find(**kwargs):
        calls.append(kwargs)
        if answer.error:
            raise answer.error
        return answer.rows

    service._matches = SimpleNamespace(
        limit_time=lambda ms: calls.append(("limit", ms)),
        find=find,
        count_files_without_text=lambda **_: 1,
    )
    return SimpleNamespace(service=service, calls=calls, answer=answer)


def test_lines_are_grouped_by_file_and_piece(grep):
    first, second, a, b, c = (uuid4() for _ in range(5))
    grep.answer.rows = [
        _row(first, a, "one"),
        _row(first, a, "two"),
        _row(first, b),
        _row(second, c),
    ]

    found = grep.service.grep(project_id=uuid4(), pattern="x")

    assert [[p.lines for p in f.pieces] for f in found.files] == [
        [["one", "two"], ["a line"]],
        [["a line"]],
    ]
    assert (found.shown, found.total_matches, found.total_files) == (4, 3, 2)
    assert grep.calls[0][0] == "limit"


def test_no_match_still_reports_files_that_could_not_be_searched(grep):
    found = grep.service.grep(project_id=uuid4(), pattern="x")
    assert (found.total_matches, found.files, found.files_without_text) == (0, [], 1)


@pytest.mark.parametrize("asked, used", [(0, 1), (50, 50), (10_000, MAX_MATCHES)])
def test_the_number_of_lines_is_bounded(grep, asked, used):
    grep.service.grep(project_id=uuid4(), pattern="x", limit=asked)
    assert grep.calls[-1]["limit"] == used


@pytest.mark.parametrize(
    "pattern", ["", "  ", "a\nb", "a\x00", "x" * (MAX_PATTERN_CHARS + 1), "***=x"]
)
def test_unusable_patterns_never_reach_the_database(grep, pattern):
    with pytest.raises(GrepPatternError):
        grep.service.grep(project_id=uuid4(), pattern=pattern)
    assert not any(isinstance(call, dict) for call in grep.calls)


@pytest.mark.parametrize("state, message", [("2201B", "literal=true"), ("57014", "too long")])
def test_pattern_errors_are_explained(grep, state, message):
    grep.answer.error = DBAPIError("", {}, SimpleNamespace(sqlstate=state))
    with pytest.raises(GrepPatternError, match=message):
        grep.service.grep(project_id=uuid4(), pattern="(")
    assert grep.calls[-1] == "rollback"


def test_other_database_errors_are_not_hidden(grep):
    grep.answer.error = DBAPIError("", {}, SimpleNamespace(sqlstate="08006"))
    with pytest.raises(DBAPIError):
        grep.service.grep(project_id=uuid4(), pattern="x")


def test_patterns_are_translated_for_postgres():
    assert _postgres_pattern(r"\bD-06\d\b") == r"\yD-06\d\y"
    assert _postgres_pattern(r"C:\\bin\B") == r"C:\\bin\Y"
    assert _literal("search(a.b)* c_d") == r"search\(a\.b\)\* c_d"


def test_long_lines_are_marked_where_they_were_cut():
    assert _shorten("short", 1, 5) == "short"
    assert _shorten("x" * 300, 1, 900) == "x" * 300 + "…"
    assert _shorten("x" * 300, 500, 900) == "…" + "x" * 300 + "…"
    assert _shorten("x" * 300, 701, 900) == "…" + "x" * 300
