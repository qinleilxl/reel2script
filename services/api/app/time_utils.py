from datetime import datetime, timezone


def as_utc(value: datetime) -> datetime:
    """Preserve aware database instants; SQLite's naive values are stored as UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
