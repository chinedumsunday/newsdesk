"""Timestamps: everything becomes timezone-aware UTC ISO-8601."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime


def parse_time(value) -> datetime | None:
    """Parse ISO-8601 (with or without offset, 'Z', or the malformed '+00:00Z'),
    RFC-2822 (RSS pubDate) or epoch seconds. Naive values are taken as UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        dt = datetime.fromtimestamp(float(value), UTC)
    else:
        s = str(value).strip()
        if re.fullmatch(r"\d{9,11}(\.\d+)?", s):
            return datetime.fromtimestamp(float(s), UTC)
        s = re.sub(r"([+-]\d\d:\d\d)Z$", r"\1", s)
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            try:
                dt = parsedate_to_datetime(s)
            except (TypeError, ValueError, IndexError):
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def to_iso(value) -> str | None:
    dt = parse_time(value)
    return dt.isoformat(timespec="seconds") if dt else None
