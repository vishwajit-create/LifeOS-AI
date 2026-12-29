"""Reminder & Calendar Telegram handlers."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import LifeOSOrchestrator
from app.agents.reminder_agent import format_reminders_and_calendar
from app.bot.keyboards import confirmation_keyboard
from app.database.models import User
from app.services import calendar_service, reminder_service, user_service
from app.services.timezone_utils import format_user_dt, parse_user_datetime

router = Router(name="reminders")
_orchestrator = LifeOSOrchestrator()


@router.message(Command("reminders", "calendar"))
@router.message(F.text == "Reminders")
async def btn_reminders(message: Message, session: AsyncSession, db_user: User) -> None:
    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    text = await format_reminders_and_calendar(
        session, user_id=db_user.id, tz_name=prefs.timezone
    )
    text += (
        "\n\n*Commands:*\n"
        "• `/remind <YYYY-MM-DD HH:MM> | <title> [| daily/weekly]`\n"
        "• `/event_add <YYYY-MM-DD HH:MM> | <title> [| deadline/birthday]`\n"
        "• Or write naturally: _\"Study DAA at 7 PM\"_"
    )
    await message.answer(text, parse_mode="Markdown")


@router.message(Command("remind"))
async def cmd_remind(message: Message, session: AsyncSession, db_user: User) -> None:
    raw = (message.text or "").split(maxsplit=1)
    if len(raw) < 2 or not raw[1].strip():
        await message.answer(
            "Usage: `/remind <YYYY-MM-DD HH:MM> | <title> [| daily/weekly]` or natural language!"
        )
        return

    arg = raw[1].strip()
    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    if "|" in arg:
        parts = [p.strip() for p in arg.split("|")]
        try:
            remind_dt = parse_user_datetime(parts[0], prefs.timezone)
        except ValueError:
            await message.answer("❌ Could not parse date/time. Try `YYYY-MM-DD HH:MM`.")
            return
        title = parts[1] if len(parts) > 1 and parts[1] else "Reminder"
        schedule_type = parts[2].lower() if len(parts) > 2 else "once"
        rem = await reminder_service.create_reminder(
            session,
            user_id=db_user.id,
            title=title,
            remind_at=remind_dt,
            schedule_type=schedule_type,
            timezone=prefs.timezone,
        )
        await message.answer(
            f"⏰ Reminder set [#{rem.id}] ({rem.schedule_type}): *{rem.title}* at {format_user_dt(rem.next_run_at, prefs.timezone)}",
            parse_mode="Markdown",
        )
        return

    # Natural language fallback routed via AI orchestrator
    result = await _orchestrator.handle_message(
        session, user=db_user, text=f"Set reminder: {arg}"
    )
    await message.answer(result.reply_text)
    for pending in result.pending_confirmations:
        await message.answer(
            f"⚠️ {pending.summary}",
            reply_markup=confirmation_keyboard(pending.id),
        )


@router.message(Command("event_add"))
async def cmd_event_add(message: Message, session: AsyncSession, db_user: User) -> None:
    raw = (message.text or "").split(maxsplit=1)
    if len(raw) < 2 or "|" not in raw[1]:
        await message.answer("Usage: `/event_add <YYYY-MM-DD HH:MM> | <title> [| event/deadline/birthday]`")
        return
    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    parts = [p.strip() for p in raw[1].split("|")]
    try:
        start_dt = parse_user_datetime(parts[0], prefs.timezone)
    except ValueError:
        await message.answer("❌ Could not parse date/time. Use `YYYY-MM-DD HH:MM`.")
        return
    title = parts[1]
    ev_type = parts[2].lower() if len(parts) > 2 else "event"
    ev = await calendar_service.create_calendar_event(
        session,
        user_id=db_user.id,
        title=title,
        start_at=start_dt,
        event_type=ev_type,
    )
    await message.answer(
        f"📅 Added {ev.event_type} [#{ev.id}]: *{ev.title}* at {format_user_dt(ev.start_at, prefs.timezone)}",
        parse_mode="Markdown",
    )
