"""Personal Task Manager command handlers."""

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.services import task_service, user_service
from app.services.timezone_utils import format_user_dt, parse_user_datetime

router = Router(name="tasks")


@router.message(Command("tasks"))
async def cmd_tasks(message: Message, session: AsyncSession, db_user: User) -> None:
    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    tasks = await task_service.list_tasks(session, user_id=db_user.id, status="pending")
    if not tasks:
        await message.answer("✅ No pending tasks! Add one with `/task_add <title>` or tell me naturally.")
        return
    lines = ["✅ *Pending Tasks:*"]
    for t in tasks:
        due = f" (due {format_user_dt(t.due_at, prefs.timezone)})" if t.due_at else ""
        lines.append(f"• [{t.id}] *{t.title}* [{t.priority}]{due}")
    await message.answer("\n".join(lines), parse_mode="Markdown")


@router.message(Command("task_add"))
async def cmd_task_add(message: Message, session: AsyncSession, db_user: User) -> None:
    raw = (message.text or "").split(maxsplit=1)
    if len(raw) < 2 or not raw[1].strip():
        await message.answer("Usage: `/task_add <title>` or `/task_add <title> | <YYYY-MM-DD HH:MM>`")
        return

    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    parts = [p.strip() for p in raw[1].split("|", maxsplit=1)]
    title = parts[0]
    due_at = None
    if len(parts) == 2 and parts[1]:
        try:
            due_at = parse_user_datetime(parts[1], prefs.timezone)
        except ValueError:
            await message.answer("Could not parse due time. Use `YYYY-MM-DD HH:MM` or ask naturally.")
            return

    task = await task_service.create_task(
        session, user_id=db_user.id, title=title, due_at=due_at
    )
    due_str = f" due {format_user_dt(task.due_at, prefs.timezone)}" if task.due_at else ""
    await message.answer(f"✅ Created task [#{task.id}]: *{task.title}*{due_str}", parse_mode="Markdown")


@router.message(Command("task_done"))
async def cmd_task_done(message: Message, session: AsyncSession, db_user: User) -> None:
    raw = (message.text or "").split(maxsplit=1)
    if len(raw) < 2 or not raw[1].strip().isdigit():
        await message.answer("Usage: `/task_done <task_id>`")
        return
    task = await task_service.complete_task(
        session, user_id=db_user.id, task_id=int(raw[1].strip())
    )
    if task is None:
        await message.answer("❌ Task not found.")
    else:
        await message.answer(f"🎉 Completed task [#{task.id}]: {task.title}")
