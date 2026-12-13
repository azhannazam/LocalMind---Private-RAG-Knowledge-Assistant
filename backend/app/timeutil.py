from datetime import UTC, datetime, timedelta


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def utcnow_iso(delta_seconds: float = 0) -> str:
    """UTC timestamp in the one format used everywhere, so string comparison is time comparison."""
    return iso(datetime.now(UTC) + timedelta(seconds=delta_seconds))
