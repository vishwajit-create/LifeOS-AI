"""Calendar events, deadlines, optional Google Calendar adapter, and weather helper."""

from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database.models import CalendarEvent
from app.services.timezone_utils import get_zone, to_user_tz, utc_now


async def create_calendar_event(
    session: AsyncSession,
    *,
    user_id: int,
    title: str,
    start_at: datetime,
    end_at: datetime | None = None,
    description: str | None = None,
    event_type: str = "event",
    all_day: bool = False,
    reminder_minutes_before: int = 30,
) -> CalendarEvent:
    """Create a calendar event or deadline."""
    clean_type = (
        event_type.lower()
        if event_type.lower() in {"event", "deadline", "exam", "birthday"}
        else "event"
    )
    event = CalendarEvent(
        user_id=user_id,
        title=title.strip(),
        description=description,
        event_type=clean_type,
        start_at=start_at,
        end_at=end_at,
        all_day=all_day,
        reminder_minutes_before=max(0, reminder_minutes_before),
        notified=False,
    )
    session.add(event)
    await session.flush()
    return event


async def list_calendar_events(
    session: AsyncSession,
    *,
    user_id: int,
    days_ahead: int = 7,
    tz_name: str = "Asia/Kolkata",
) -> list[CalendarEvent]:
    """List upcoming events within N days from start of local today."""
    zone = get_zone(tz_name)
    now_local = to_user_tz(utc_now(), tz_name)
    start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    end_local = start_local + timedelta(days=max(1, days_ahead))
    stmt = (
        select(CalendarEvent)
        .where(
            CalendarEvent.user_id == user_id,
            CalendarEvent.start_at >= start_local.astimezone(timezone.utc),
            CalendarEvent.start_at < end_local.astimezone(timezone.utc),
        )
        .order_by(CalendarEvent.start_at.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_today_events(
    session: AsyncSession, *, user_id: int, tz_name: str = "Asia/Kolkata"
) -> list[CalendarEvent]:
    """List calendar events occurring today in the user's timezone."""
    return await list_calendar_events(
        session, user_id=user_id, days_ahead=1, tz_name=tz_name
    )


async def delete_calendar_event(
    session: AsyncSession, *, user_id: int, event_id: int
) -> bool:
    """Delete a calendar event owned by the user."""
    res = await session.execute(
        delete(CalendarEvent).where(
            CalendarEvent.id == event_id, CalendarEvent.user_id == user_id
        )
    )
    return (res.rowcount or 0) > 0


async def get_due_calendar_notifications(
    session: AsyncSession,
) -> list[CalendarEvent]:
    """Return unnotified events whose reminder lead time has been reached."""
    now = utc_now()
    stmt = select(CalendarEvent).where(
        CalendarEvent.notified.is_(False),
        CalendarEvent.start_at >= now - timedelta(minutes=5),
    )
    events = list((await session.execute(stmt)).scalars().all())
    due = []
    for ev in events:
        trigger_at = ev.start_at - timedelta(minutes=ev.reminder_minutes_before)
        if trigger_at <= now:
            due.append(ev)
    return due


async def fetch_weather_summary(city: str | None = None) -> str | None:
    """Fetch brief current weather using Open-Meteo geocoding + forecast (no API key needed)."""
    target_city = (city or get_settings().weather_city or "").strip()
    if not target_city:
        return None
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            geo = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": target_city, "count": 1, "language": "en"},
            )
            results = geo.json().get("results") or []
            if not results:
                return None
            lat, lon = results[0]["latitude"], results[0]["longitude"]
            resolved_name = results[0].get("name", target_city)
            fc = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,wind_speed_10m",
                },
            )
            cur = fc.json().get("current", {})
            temp = cur.get("temperature_2m")
            hum = cur.get("relative_humidity_2m")
            if temp is None:
                return None
            return f"{resolved_name}: {temp}°C (Humidity {hum}%)"
    except Exception:
        return None
