"""Persistent reminder, notification logging, and automation rule service."""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AutomationRule, NotificationLog, Reminder
from app.services.timezone_utils import compute_next_cron, to_user_tz, utc_now


async def create_reminder(
    session: AsyncSession,
    *,
    user_id: int,
    title: str,
    remind_at: datetime,
    message: str | None = None,
    schedule_type: str = "once",
    cron_expr: str | None = None,
    timezone: str = "Asia/Kolkata",
    requires_checkin: bool = False,
) -> Reminder:
    """Persist a one-time or recurring reminder."""
    clean_type = schedule_type.lower()
    if clean_type not in {"once", "daily", "weekly", "cron"}:
        clean_type = "once"

    if clean_type == "daily" and not cron_expr:
        local = to_user_tz(remind_at, timezone)
        cron_expr = f"{local.minute} {local.hour} * * *"
    elif clean_type == "weekly" and not cron_expr:
        local = to_user_tz(remind_at, timezone)
        dow = (local.weekday() + 1) % 7  # cron Sunday=0
        cron_expr = f"{local.minute} {local.hour} * * {dow}"

    reminder = Reminder(
        user_id=user_id,
        title=title.strip(),
        message=message or title.strip(),
        schedule_type=clean_type,
        cron_expr=cron_expr,
        timezone=timezone,
        remind_at=remind_at,
        next_run_at=remind_at,
        requires_checkin=requires_checkin,
        status="active",
        retry_count=0,
    )
    session.add(reminder)
    await session.flush()
    return reminder


async def list_reminders(
    session: AsyncSession, *, user_id: int, status: str = "active"
) -> list[Reminder]:
    """List reminders for the user."""
    stmt = select(Reminder).where(Reminder.user_id == user_id)
    if status != "all":
        stmt = stmt.where(Reminder.status == status)
    stmt = stmt.order_by(Reminder.next_run_at.asc().nulls_last())
    return list((await session.execute(stmt)).scalars().all())


async def cancel_reminder(
    session: AsyncSession, *, user_id: int, reminder_id: int
) -> Reminder | None:
    """Cancel an active reminder."""
    stmt = select(Reminder).where(
        Reminder.id == reminder_id, Reminder.user_id == user_id
    )
    rem = (await session.execute(stmt)).scalar_one_or_none()
    if rem is None:
        return None
    rem.status = "cancelled"
    rem.next_run_at = None
    await session.flush()
    return rem


async def get_due_reminders(session: AsyncSession, *, limit: int = 50) -> list[Reminder]:
    """Return active reminders whose next_run_at <= now (includes missed jobs after restarts)."""
    now = utc_now()
    stmt = (
        select(Reminder)
        .where(
            Reminder.status == "active",
            Reminder.next_run_at.is_not(None),
            Reminder.next_run_at <= now,
        )
        .order_by(Reminder.next_run_at.asc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())


async def mark_reminder_dispatched(
    session: AsyncSession, reminder: Reminder, *, success: bool, error: str | None = None
) -> None:
    """Advance recurring schedule or complete/retry reminder after dispatch."""
    now = utc_now()
    if success:
        reminder.last_run_at = now
        reminder.retry_count = 0
        if reminder.schedule_type == "once":
            reminder.status = "completed"
            reminder.next_run_at = None
        elif reminder.cron_expr:
            reminder.next_run_at = compute_next_cron(
                reminder.cron_expr, reminder.timezone, base_utc=now
            )
        else:
            reminder.next_run_at = now + timedelta(days=1)
    else:
        reminder.retry_count += 1
        if reminder.retry_count >= 3:
            reminder.status = "failed"
            reminder.next_run_at = None
        else:
            reminder.next_run_at = now + timedelta(minutes=2 * reminder.retry_count)

    await session.flush()


async def log_notification(
    session: AsyncSession,
    *,
    user_id: int,
    source_type: str,
    source_id: int | None,
    content: str,
    status: str = "sent",
    error_message: str | None = None,
) -> NotificationLog:
    """Record dispatched notification."""
    log = NotificationLog(
        user_id=user_id,
        channel="telegram",
        source_type=source_type,
        source_id=source_id,
        content=content,
        status=status,
        error_message=error_message,
    )
    session.add(log)
    await session.flush()
    return log


async def list_automation_rules(
    session: AsyncSession, *, user_id: int
) -> list[AutomationRule]:
    """List user's automation rules."""
    stmt = (
        select(AutomationRule)
        .where(AutomationRule.user_id == user_id)
        .order_by(AutomationRule.id.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def upsert_automation_rule(
    session: AsyncSession,
    *,
    user_id: int,
    rule_type: str,
    name: str,
    cron_expr: str,
    timezone: str = "Asia/Kolkata",
    is_active: bool = True,
) -> AutomationRule:
    """Create or update a user automation rule."""
    stmt = select(AutomationRule).where(
        AutomationRule.user_id == user_id,
        AutomationRule.rule_type == rule_type,
    )
    rule = (await session.execute(stmt)).scalar_one_or_none()
    next_run = compute_next_cron(cron_expr, timezone) if is_active else None
    if rule is None:
        rule = AutomationRule(
            user_id=user_id,
            name=name,
            rule_type=rule_type,
            cron_expr=cron_expr,
            timezone=timezone,
            is_active=is_active,
            next_run_at=next_run,
        )
        session.add(rule)
    else:
        rule.name = name
        rule.cron_expr = cron_expr
        rule.timezone = timezone
        rule.is_active = is_active
        rule.next_run_at = next_run
    await session.flush()
    return rule


async def get_due_automation_rules(session: AsyncSession) -> list[AutomationRule]:
    """Return active automation rules due now."""
    now = utc_now()
    stmt = select(AutomationRule).where(
        AutomationRule.is_active.is_(True),
        AutomationRule.next_run_at.is_not(None),
        AutomationRule.next_run_at <= now,
    )
    return list((await session.execute(stmt)).scalars().all())


async def advance_automation_rule(
    session: AsyncSession, rule: AutomationRule
) -> None:
    """Compute next run timestamp for an automation rule."""
    now = utc_now()
    rule.last_run_at = now
    rule.next_run_at = compute_next_cron(rule.cron_expr, rule.timezone, base_utc=now)
    await session.flush()
