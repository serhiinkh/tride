"""Dates of documents, with how exact they are.

A document may say only "March 2026" or "2026". Such a date is stored as the
first day of that period together with its precision, so nobody is shown a day
that the document never named.
"""

import re
from datetime import datetime, timezone
from typing import Any, Literal

DatePrecision = Literal["year", "month", "day"]

_PARTIAL = re.compile(r"(\d{4})(?:-(\d{1,2}))?")


def parse_date(value: Any) -> tuple[datetime | None, DatePrecision | None]:
    """Read `2026`, `2026-03`, `2026-03-15` or a full ISO 8601 timestamp."""
    text = str(value or "").strip()
    try:
        if match := _PARTIAL.fullmatch(text):
            year, month = match.groups()
            first_day = datetime(int(year), int(month or 1), 1, tzinfo=timezone.utc)
            return first_day, "month" if month else "year"
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None, None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed, "day"


def format_date(value: datetime | None, precision: str | None) -> str | None:
    """The date as exactly as it is known. Unknown precision keeps the timestamp."""
    if value is None:
        return None
    if precision == "year":
        return f"{value:%Y}"
    if precision == "month":
        return f"{value:%Y-%m}"
    if precision == "day" and (value.hour, value.minute, value.second) == (0, 0, 0):
        return f"{value:%Y-%m-%d}"
    return value.isoformat()


# For every prompt or tool that shows `describe_dates`.
DATE_RULE = (
    "A file may show dates. 'dated' and 'valid from' were read from the document by a model "
    "and can be wrong. 'last changed' only says when the file changed. When files disagree, "
    "use the dates to find the one that applies to the time in question, and say that the "
    "other file differs. A file that is valid from a later day does not apply yet. A newer "
    "date alone does not prove that a statement is right."
)


def describe_dates(
    *,
    event_at: datetime | None = None,
    event_precision: str | None = None,
    effective_at: datetime | None = None,
    effective_precision: str | None = None,
    changed_at: datetime | None = None,
) -> str | None:
    """What is known about the age of a document, such as "dated 2026-12, valid from
    2027-02-01". Never pass the day a file was uploaded as `changed_at`. It says nothing
    about the content and would make an old document look new."""

    def day(value: datetime | None, precision: str | None) -> str | None:
        text = format_date(value, precision)
        return text[:10] if text else None

    event, effective = day(event_at, event_precision), day(effective_at, effective_precision)
    parts = [f"dated {event}"] if event else []
    if effective and effective != event:
        parts.append(f"valid from {effective}")
    if not parts and changed_at is not None:
        parts.append(f"last changed {day(changed_at, 'day')}")
    return ", ".join(parts) or None
