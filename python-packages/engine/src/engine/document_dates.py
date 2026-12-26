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
