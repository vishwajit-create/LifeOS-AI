"""Persistent background jobs: reminders, calendar alerts, automations, and uptime checks."""

from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.personal_agent import (
    build_daily_overview_data,
    format_daily_overview_text,
)
from app.agents.study_agent import get_formatted_progress
from app.database.models import User
from app.services import (
    calendar_service,
    finance_service,
    monitoring_service,
    reminder_service,
    study_service,
    task_service,
    user_service,
)
from app.services.timezone_utils import format_user_dt

SendTelegramFn = Callable[[int, str, Any | None], Awaitable[bool]]


async def _get_user_telegram_id(session: AsyncSession, user_id: int) -> int | None:
    stmt = select(User.telegram_id).where(User.id == user_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def process_due_reminders(
    session: AsyncSession, send_fn: SendTelegramFn
) -> int:
    """Dispatch all due reminders (including missed ones after downtime)."""
    due = await reminder_service.get_due_reminders(session)
    processed = 0
    for rem in due:
        tg_id = await _get_user_telegram_id(session, rem.user_id)
        if tg_id is None:
            continue
        text = f"⏰ *Reminder:* {rem.title}"
        if rem.message and rem.message != rem.title:
            text += f"\n{rem.message}"
        if rem.requires_checkin:
            text += "\n\nDid you complete this? Reply or tap below."

        metadata = {"reminder_id": rem.id, "requires_checkin": rem.requires_checkin}
        try:
            ok = await send_fn(tg_id, text, metadata)
            await reminder_service.mark_reminder_dispatched(session, rem, success=ok)
            await reminder_service.log_notification(
                session,
                user_id=rem.user_id,
                source_type="reminder",
                source_id=rem.id,
                content=text,
                status="sent" if ok else "failed",
            )
            processed += 1
        except Exception as exc:
            await reminder_service.mark_reminder_dispatched(
                session, rem, success=False, error=str(exc)
            )
            await reminder_service.log_notification(
                session,
                user_id=rem.user_id,
                source_type="reminder",
                source_id=rem.id,
                content=text,
                status="failed",
                error_message=str(exc),
            )
    return processed


async def process_due_calendar_events(
    session: AsyncSession, send_fn: SendTelegramFn
) -> int:
    """Send pre-event notifications for upcoming calendar events."""
    events = await calendar_service.get_due_calendar_notifications(session)
    sent = 0
    for ev in events:
        tg_id = await _get_user_telegram_id(session, ev.user_id)
        if tg_id is None:
            continue
        prefs = await user_service.get_preferences(session, user_id=ev.user_id)
        when = format_user_dt(ev.start_at, prefs.timezone)
        text = f"📅 *Upcoming {ev.event_type.title()}:* {ev.title}\n🕒 {when}"
        ok = await send_fn(tg_id, text, None)
        if ok:
            ev.notified = True
            await reminder_service.log_notification(
                session,
                user_id=ev.user_id,
                source_type="calendar",
                source_id=ev.id,
                content=text,
                status="sent",
            )
            sent += 1
    await session.flush()
    return sent


async def process_due_automations(
    session: AsyncSession, send_fn: SendTelegramFn
) -> int:
    """Execute due morning briefings, evening check-ins, and weekly reports."""
    rules = await reminder_service.get_due_automation_rules(session)
    count = 0
    for rule in rules:
        tg_id = await _get_user_telegram_id(session, rule.user_id)
        if tg_id is None:
            continue
        prefs = await user_service.get_preferences(session, user_id=rule.user_id)
        if not prefs.notifications_enabled:
            await reminder_service.advance_automation_rule(session, rule)
            continue

        text = ""
        if rule.rule_type == "morning_briefing":
            data = await build_daily_overview_data(
                session,
                user_id=rule.user_id,
                tz_name=prefs.timezone,
                weather_city=prefs.weather_city,
                include_weather=True,
            )
            text = format_daily_overview_text(
                data, greeting="Good morning! Here is your daily briefing:"
            )
        elif rule.rule_type == "evening_checkin":
            stats = await task_service.get_daily_task_stats(
                session, user_id=rule.user_id, tz_name=prefs.timezone
            )
            text = (
                "🌙 *Evening Progress Check-in*\n"
                f"• Completed today: {stats['completed_today']}\n"
                f"• Pending tasks: {stats['pending']}\n"
                "Reply with what you finished or any updates for tomorrow!"
            )
        elif rule.rule_type == "weekly_report":
            report = await finance_service.get_monthly_report(
                session, user_id=rule.user_id, tz_name=prefs.timezone
            )
            study_text = await get_formatted_progress(session, user_id=rule.user_id)
            exams = await study_service.list_upcoming_exams(
                session, user_id=rule.user_id, within_days=14
            )
            text = (
                "📈 *Weekly LifeOS Report*\n"
                f"• Month Income: ₹{report['total_income']}\n"
                f"• Month Expense: ₹{report['total_expense']}\n"
                f"• Upcoming Exams (14d): {len(exams)}\n\n"
                f"{study_text}"
            )
        else:
            text = f"🤖 *Automation ({rule.name})* triggered."

        ok = await send_fn(tg_id, text, None)
        await reminder_service.advance_automation_rule(session, rule)
        await reminder_service.log_notification(
            session,
            user_id=rule.user_id,
            source_type="automation",
            source_id=rule.id,
            content=text,
            status="sent" if ok else "failed",
        )
        count += 1
    return count


async def process_uptime_checks(
    session: AsyncSession,
    send_fn: SendTelegramFn,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """Check due monitored websites/APIs and alert user on downtime or recovery."""
    services = await monitoring_service.get_due_monitored_services(session)
    checked = 0
    for svc in services:
        res = await monitoring_service.check_service_health(
            session, svc, transport=transport
        )
        checked += 1
        transition = res.get("state_changed_to")
        if transition in ("down", "recovered"):
            tg_id = await _get_user_telegram_id(session, svc.user_id)
            if tg_id is None:
                continue
            if transition == "down":
                text = (
                    f"🚨 *Developer Alert: Service Down*\n"
                    f"• Service: {svc.name}\n"
                    f"• URL: {svc.url}\n"
                    f"• Error: {res.get('error') or res.get('status_code')}"
                )
            else:
                text = (
                    f"✅ *Service Recovered*\n"
                    f"• Service: {svc.name} ({svc.url})\n"
                    f"• Status: HTTP {res.get('status_code')} ({res.get('response_ms')}ms)"
                )
            await send_fn(tg_id, text, None)
            await reminder_service.log_notification(
                session,
                user_id=svc.user_id,
                source_type="uptime_alert",
                source_id=svc.id,
                content=text,
                status="sent",
            )
    return checked
