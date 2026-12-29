"""Task manager, reminder recurrence, calendar events, and persistence tests."""

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.database.session import dispose_engine, get_db_session
from app.services import calendar_service, reminder_service, task_service
from app.services.timezone_utils import parse_user_datetime, utc_now


@pytest.mark.asyncio
async def test_tasks_persist_across_session_restart(
    db_session: AsyncSession, admin_user: User
):
    due = parse_user_datetime("2026-12-31 18:00", "Asia/Kolkata")
    task = await task_service.create_task(
        db_session,
        user_id=admin_user.id,
        title="Complete DBMS assignment",
        priority="high",
        due_at=due,
    )
    await db_session.commit()
    task_id = task.id

    # Simulate backend restart by disposing engine and opening new session
    await dispose_engine()
    async with get_db_session() as fresh_session:
        tasks = await task_service.list_tasks(fresh_session, user_id=admin_user.id)
        assert any(t.id == task_id and t.title == "Complete DBMS assignment" for t in tasks)

        completed = await task_service.complete_task(
            fresh_session, user_id=admin_user.id, task_id=task_id
        )
        assert completed is not None
        assert completed.status == "completed"


@pytest.mark.asyncio
async def test_recurring_reminder_and_calendar_event(
    db_session: AsyncSession, admin_user: User
):
    past = utc_now() - timedelta(minutes=2)
    rem = await reminder_service.create_reminder(
        db_session,
        user_id=admin_user.id,
        title="Take revision",
        remind_at=past,
        schedule_type="weekly",
        timezone="Asia/Kolkata",
    )
    assert rem.cron_expr is not None

    due = await reminder_service.get_due_reminders(db_session)
    assert any(r.id == rem.id for r in due)

    await reminder_service.mark_reminder_dispatched(db_session, rem, success=True)
    assert rem.status == "active"
    assert rem.next_run_at is not None
    assert rem.next_run_at > utc_now()

    ev = await calendar_service.create_calendar_event(
        db_session,
        user_id=admin_user.id,
        title="DAA Assignment Deadline",
        start_at=utc_now() + timedelta(minutes=10),
        event_type="deadline",
        reminder_minutes_before=30,
    )
    due_evs = await calendar_service.get_due_calendar_notifications(db_session)
    assert any(e.id == ev.id for e in due_evs)
