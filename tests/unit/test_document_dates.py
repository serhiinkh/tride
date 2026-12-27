"""Document dates are kept and shown only as exactly as the document gives them."""

from datetime import datetime, timezone

import pytest

from engine.document_dates import describe_dates, format_date, parse_date
from engine.services.summarization_service import _SYSTEM_PROMPT, _parse_response


@pytest.mark.parametrize(
    ("given", "stored", "precision", "shown"),
    [
        ("2026", "2026-01-01T00:00:00+00:00", "year", "2026"),
        (2026, "2026-01-01T00:00:00+00:00", "year", "2026"),
        ("2026-03", "2026-03-01T00:00:00+00:00", "month", "2026-03"),
        ("2026-03-15", "2026-03-15T00:00:00+00:00", "day", "2026-03-15"),
        ("2026-03-15T00:00:00Z", "2026-03-15T00:00:00+00:00", "day", "2026-03-15"),
        (
            "2026-06-03T12:12:00-03:00",
            "2026-06-03T12:12:00-03:00",
            "day",
            "2026-06-03T12:12:00-03:00",
        ),
    ],
)
def test_dates_keep_their_precision(given, stored, precision, shown):
    value, found = parse_date(given)

    assert (value.isoformat(), found) == (stored, precision)
    assert format_date(value, found) == shown


@pytest.mark.parametrize("given", [None, "", "null", "2026-13", "0000", "March 2026"])
def test_unreadable_dates_are_left_out(given):
    assert parse_date(given) == (None, None)


def test_unknown_precision_shows_the_stored_timestamp():
    value, _ = parse_date("2026-03")

    assert format_date(value, None) == "2026-03-01T00:00:00+00:00"
    assert format_date(None, "month") is None


def test_label_response_keeps_precision():
    parsed = _parse_response(
        '{"summary": "s", "label": "Incident report", "event_at": "2026-03", "effective_at": null}'
    )

    assert (parsed.event_precision, parsed.effective_precision) == ("month", None)


def test_labeling_prompt_dates_a_log_by_its_latest_entry():
    assert "month of the latest entry" in _SYSTEM_PROMPT


def test_a_date_from_the_document_wins_over_the_day_the_file_changed():
    march = datetime(2026, 3, 1, tzinfo=timezone.utc)
    changed = datetime(2026, 12, 20, 9, 30, tzinfo=timezone.utc)

    assert (
        describe_dates(event_at=march, event_precision="month", changed_at=changed)
        == "dated 2026-03"
    )
    assert describe_dates(changed_at=changed) == "last changed 2026-12-20"
    # One date for both is said once.
    both = {"event_at": march, "event_precision": "day", "effective_at": march}
    assert describe_dates(**both, effective_precision="day") == "dated 2026-03-01"
    assert describe_dates() is None
