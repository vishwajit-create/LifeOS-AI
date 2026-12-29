"""Reminder & Calendar agent helpers."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import calendar_service, reminder_service
from app.services.timezone_utils import format_user_dt

REMINDER_INSTRUCTIONS = (
    "Reminder & Calendar Agent: schedule one-time or recurring reminders (daily, weekly, cron), "
    "manage calendar events, assignment deadlines, birthdays, and follow-up check-ins. "
    "Use user's timezone (Asia/Kolkata default). If user asks for two reminders (e.g., study at 7 AM "
    "and check completion at 9 PM), call create_reminder twice."
)


async def format_reminders_and_calendar(
    session: AsyncSession, *, user_id: int, tz_name: str = "Asia/Kolkata"
) -> str:
    """Format active reminders and next 7 days of calendar events."""
    reminders = await reminder_service.list_reminders(
        session, user_id=user_id, status="active"
    )
    events = await calendar_service.list_calendar_events(
        session, user_id=user_id, days_ahead=7, tz_name=tz_name
    )

    lines = ["⏰ *Active Reminders*"]
    if reminders:
        for r in reminders[:12]:
            rec = f" [{r.schedule_type}]" if r.schedule_type != "once" else ""
            lines.append(
                f"  • [{r.id}] {r.title}{rec} — {format_user_dt(r.next_run_at, tz_name)}"
            )
    else:
        lines.append("  • No active reminders")

    lines.append("\n📅 *Upcoming Calendar (Next 7 Days)*")
    if events:
        for e in events[:12]:
            lines.append(
                f"  • [{e.id}] ({e.event_type}) {e.title} — {format_user_dt(e.start_at, tz_name)}"
            )
    else:
        lines.append("  • No events in the next 7 days")

    return "\n".join(lines)
