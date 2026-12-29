"""Personal AI Assistant module: daily briefing and personal knowledge formatting."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import (
    calendar_service,
    finance_service,
    reminder_service,
    study_service,
    task_service,
    user_service,
)
from app.services.dev_service import list_project_tasks
from app.services.timezone_utils import format_user_dt

PERSONAL_INSTRUCTIONS = (
    "Personal Assistant: handle general conversation, personal memories, daily planning, "
    "task creation/updates, and daily summaries in English or Hindi matching the user."
)


async def build_daily_overview_data(
    session: AsyncSession,
    *,
    user_id: int,
    tz_name: str = "Asia/Kolkata",
    weather_city: str | None = None,
    include_weather: bool = False,
) -> dict:
    """Aggregate today's reminders, tasks, study exams, dev tasks, finances, and events."""
    reminders = await reminder_service.list_reminders(
        session, user_id=user_id, status="active"
    )
    tasks = await task_service.list_tasks(session, user_id=user_id, status="pending", limit=10)
    dev_tasks = await list_project_tasks(session, user_id=user_id, status="pending")
    events = await calendar_service.list_today_events(
        session, user_id=user_id, tz_name=tz_name
    )
    exams = await study_service.list_upcoming_exams(session, user_id=user_id, within_days=14)
    balance = await finance_service.get_balance_summary(
        session, user_id=user_id, tz_name=tz_name
    )
    memories = await user_service.search_memories(session, user_id=user_id, limit=5)

    weather = (
        await calendar_service.fetch_weather_summary(weather_city)
        if include_weather
        else None
    )

    return {
        "reminders": [
            {"id": r.id, "title": r.title, "when": format_user_dt(r.next_run_at, tz_name)}
            for r in reminders[:6]
        ],
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "priority": t.priority,
                "due": format_user_dt(t.due_at, tz_name) if t.due_at else None,
            }
            for t in tasks[:8]
        ],
        "dev_tasks": [{"id": dt.id, "title": dt.title} for dt in dev_tasks[:5]],
        "events": [
            {"id": e.id, "title": e.title, "when": format_user_dt(e.start_at, tz_name)}
            for e in events[:6]
        ],
        "exams": [
            {"id": ex.id, "title": ex.title, "when": format_user_dt(ex.exam_at, tz_name)}
            for ex in exams[:5]
        ],
        "month_expense": balance["month_expense"],
        "month_income": balance["month_income"],
        "memories": [m.content for m in memories],
        "weather": weather,
    }


def format_daily_overview_text(data: dict, greeting: str = "Good day! Here is your LifeOS summary:") -> str:
    """Render aggregated daily overview dict into readable Telegram text."""
    lines = [f"🌟 *{greeting}*"]
    if data.get("weather"):
        lines.append(f"🌤 *Weather:* {data['weather']}")

    lines.append("\n⏰ *Upcoming Reminders*")
    if data["reminders"]:
        for r in data["reminders"]:
            lines.append(f"  • [{r['id']}] {r['title']} ({r['when']})")
    else:
        lines.append("  • None scheduled")

    lines.append("\n✅ *Pending Tasks*")
    if data["tasks"]:
        for t in data["tasks"]:
            due = f" — due {t['due']}" if t["due"] else ""
            lines.append(f"  • [{t['id']}] {t['title']} ({t['priority']}){due}")
    else:
        lines.append("  • All caught up!")

    lines.append("\n📅 *Today's Calendar & Upcoming Exams*")
    if data["events"] or data["exams"]:
        for e in data["events"]:
            lines.append(f"  • 📌 {e['title']} ({e['when']})")
        for ex in data["exams"]:
            lines.append(f"  • 🎓 Exam: {ex['title']} ({ex['when']})")
    else:
        lines.append("  • No events today")

    lines.append("\n💻 *Pending Dev Tasks*")
    if data["dev_tasks"]:
        for dt in data["dev_tasks"]:
            lines.append(f"  • [{dt['id']}] {dt['title']}")
    else:
        lines.append("  • None")

    lines.append(
        f"\n💰 *Monthly Finances:* Spent ₹{data['month_expense']} | Income ₹{data['month_income']}"
    )
    return "\n".join(lines)
