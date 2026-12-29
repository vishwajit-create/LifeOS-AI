"""Personal task management service."""

from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Task
from app.services.timezone_utils import to_user_tz, utc_now


async def create_task(
    session: AsyncSession,
    *,
    user_id: int,
    title: str,
    description: str | None = None,
    priority: str = "medium",
    category: str = "personal",
    due_at: datetime | None = None,
) -> Task:
    """Create a new personal task."""
    valid_priority = priority.lower() if priority.lower() in {"low", "medium", "high", "urgent"} else "medium"
    task = Task(
        user_id=user_id,
        title=title.strip(),
        description=description,
        priority=valid_priority,
        category=category.strip() or "personal",
        due_at=due_at,
        status="pending",
    )
    session.add(task)
    await session.flush()
    return task


async def list_tasks(
    session: AsyncSession,
    *,
    user_id: int,
    status: str | None = "pending",
    limit: int = 30,
) -> list[Task]:
    """List tasks belonging to the user."""
    stmt = select(Task).where(Task.user_id == user_id)
    if status and status != "all":
        stmt = stmt.where(Task.status == status)
    stmt = stmt.order_by(Task.due_at.asc().nulls_last(), Task.id.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def update_task(
    session: AsyncSession,
    *,
    user_id: int,
    task_id: int,
    title: str | None = None,
    priority: str | None = None,
    status: str | None = None,
    due_at: datetime | None = None,
) -> Task | None:
    """Update fields of a user-owned task."""
    stmt = select(Task).where(Task.id == task_id, Task.user_id == user_id)
    task = (await session.execute(stmt)).scalar_one_or_none()
    if task is None:
        return None
    if title is not None:
        task.title = title.strip()
    if priority is not None and priority.lower() in {"low", "medium", "high", "urgent"}:
        task.priority = priority.lower()
    if status is not None and status.lower() in {"pending", "in_progress", "completed", "cancelled"}:
        task.status = status.lower()
        if task.status == "completed":
            task.completed_at = utc_now()
    if due_at is not None:
        task.due_at = due_at
    await session.flush()
    return task


async def complete_task(
    session: AsyncSession, *, user_id: int, task_id: int
) -> Task | None:
    """Mark a task as completed."""
    return await update_task(session, user_id=user_id, task_id=task_id, status="completed")


async def delete_task(
    session: AsyncSession, *, user_id: int, task_id: int
) -> bool:
    """Delete a task owned by the user."""
    stmt = delete(Task).where(Task.id == task_id, Task.user_id == user_id)
    res = await session.execute(stmt)
    return (res.rowcount or 0) > 0


async def get_tasks_due_soon(
    session: AsyncSession, *, user_id: int, within_hours: int = 24
) -> list[Task]:
    """Return pending/in-progress tasks due within N hours."""
    cutoff = utc_now() + timedelta(hours=within_hours)
    stmt = (
        select(Task)
        .where(
            Task.user_id == user_id,
            Task.status.in_(["pending", "in_progress"]),
            Task.due_at.is_not(None),
            Task.due_at <= cutoff,
        )
        .order_by(Task.due_at.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def get_daily_task_stats(
    session: AsyncSession, *, user_id: int, tz_name: str = "Asia/Kolkata"
) -> dict[str, int]:
    """Compute pending and today-completed counts."""
    all_tasks = await list_tasks(session, user_id=user_id, status="all", limit=200)
    today_local = to_user_tz(utc_now(), tz_name).date()
    pending = sum(1 for t in all_tasks if t.status in ("pending", "in_progress"))
    completed_today = sum(
        1
        for t in all_tasks
        if t.status == "completed"
        and t.completed_at is not None
        and to_user_tz(t.completed_at, tz_name).date() == today_local
    )
    return {"pending": pending, "completed_today": completed_today}
