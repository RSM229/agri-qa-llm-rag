"""Shared utility helpers."""
from datetime import datetime, timezone


def to_iso(dt: datetime | None) -> str | None:
    """Serialize a naive datetime (assumed UTC) to ISO-8601 with +00:00 suffix.

    SQLite's ``current_timestamp()`` stores UTC time as a naive datetime.
    Without an explicit timezone suffix, JavaScript's ``new Date()`` misinterprets
    it as local time, causing an 8-hour offset for UTC+8 users.  This helper
    appends ``+00:00`` so browsers correctly convert UTC → local time.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()
