"""Persistent scheduler and automation rule tests."""

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.scheduler.jobs import process_due_automations, process_due_reminders
from app.services import reminder_service
from app.services.timezone_utils import utc_now


@pytest.mark.asyncio
async def test_scheduler_dispatches_reminders_and_automations(
    db_session: AsyncSession, admin_user: User
):
    await reminder_service.create_reminder(
        db_session,
        user_id=admin_user.id,
        title="Study DBMS",
        remind_at=utc_now() - timedelta(minutes=1),
        schedule_type="once",
        requires_checkin=True,
    )

    rules = await reminder_service.list_automation_rules(
        db_session, user_id=admin_user.id
    )
    assert len(rules) >= 3
    # Force morning_briefing rule to be due now
    morning = next(r for r in rules if r.rule_type == "morning_briefing")
    morning.next_run_at = utc_now() - timedelta(minutes=1)
    await db_session.flush()

    delivered: list[tuple[int, str]] = []

    async def fake_send(tg_id: int, text: str, meta=None) -> bool:
        delivered.append((tg_id, text))
        return True

    rem_count = await process_due_reminders(db_session, fake_send)
    auto_count = await process_due_automations(db_session, fake_send)

    assert rem_count == 1
    assert auto_count == 1
    assert any("Study DBMS" in msg for _, msg in delivered)
    assert any("Good morning!" in msg for _, msg in delivered)
