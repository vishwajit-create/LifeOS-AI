"""Timezone-aware date/time and cron utilities (UTC storage, Asia/Kolkata display)."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from croniter import croniter


def utc_now() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(timezone.utc)


def get_zone(tz_name: str | None = None) -> ZoneInfo:
    """Return ZoneInfo safely defaulting to Asia/Kolkata."""
    try:
        return ZoneInfo(tz_name or "Asia/Kolkata")
    except Exception:
        return ZoneInfo("Asia/Kolkata")


def to_utc(dt: datetime, tz_name: str = "Asia/Kolkata") -> datetime:
    """Convert naive or aware datetime to UTC."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=get_zone(tz_name))
    return dt.astimezone(timezone.utc)


def to_user_tz(dt: datetime, tz_name: str = "Asia/Kolkata") -> datetime:
    """Convert UTC (or naive UTC) datetime to user's local timezone."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(get_zone(tz_name))


def format_user_dt(dt: datetime | None, tz_name: str = "Asia/Kolkata") -> str:
    """Format datetime human-readably in user's local timezone."""
    if dt is None:
        return "—"
    local = to_user_tz(dt, tz_name)
    return local.strftime("%d %b %Y, %I:%M %p %Z")


def parse_user_datetime(value: str, tz_name: str = "Asia/Kolkata") -> datetime:
    """Parse ISO-8601 or common date/time strings in user's timezone into UTC."""
    text = value.strip()
    zone = get_zone(tz_name)
    now_local = datetime.now(zone)

    lowered = text.lower()
    if lowered in {"now", "abhi"}:
        return utc_now()

    # Handle relative shorthand like "in 30m", "in 2h"
    if lowered.startswith("in "):
        part = lowered[3:].strip()
        if part.endswith("m") and part[:-1].isdigit():
            return utc_now() + timedelta(minutes=int(part[:-1]))
        if part.endswith("h") and part[:-1].isdigit():
            return utc_now() + timedelta(hours=int(part[:-1]))

    # Try ISO format first
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return to_utc(parsed, tz_name)
    except ValueError:
        pass

    # Try common formats
    formats = [
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %I:%M %p",
        "%d-%m-%Y %H:%M",
        "%d-%m-%Y %I:%M %p",
        "%Y-%m-%d",
        "%H:%M",
        "%I:%M %p",
    ]
    for fmt in formats:
        try:
            parsed = datetime.strptime(text, fmt)
            if fmt in ("%H:%M", "%I:%M %p"):
                parsed = now_local.replace(
                    hour=parsed.hour, minute=parsed.minute, second=0, microsecond=0
                )
                if parsed <= now_local:
                    parsed += timedelta(days=1)
            return to_utc(parsed, tz_name)
        except ValueError:
            continue

    raise ValueError(f"Could not parse datetime string: {value!r}")


def compute_next_cron(
    cron_expr: str, tz_name: str = "Asia/Kolkata", base_utc: datetime | None = None
) -> datetime:
    """Compute the next UTC occurrence for a 5-field cron expression in user's timezone."""
    zone = get_zone(tz_name)
    base = to_user_tz(base_utc or utc_now(), tz_name)
    itr = croniter(cron_expr, base)
    next_local = itr.get_next(datetime)
    if next_local.tzinfo is None:
        next_local = next_local.replace(tzinfo=zone)
    return next_local.astimezone(timezone.utc)


def current_month_str(tz_name: str = "Asia/Kolkata") -> str:
    """Return YYYY-MM for the user's current local month."""
    return to_user_tz(utc_now(), tz_name).strftime("%Y-%m")
