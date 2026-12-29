"""User, preference, conversation, memory, and privacy management service."""

from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database.models import (
    AutomationRule,
    Conversation,
    Memory,
    Message,
    Task,
    User,
    UserPreference,
)
from app.services.timezone_utils import compute_next_cron


async def get_or_create_user(
    session: AsyncSession,
    *,
    telegram_id: int,
    username: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
) -> User:
    """Fetch existing user by Telegram ID or create user + default preferences + default automations."""
    stmt = select(User).where(User.telegram_id == telegram_id)
    user = (await session.execute(stmt)).scalar_one_or_none()
    settings = get_settings()

    if user is None:
        user = User(
            telegram_id=telegram_id,
            username=username,
            first_name=first_name,
            last_name=last_name,
            is_admin=(telegram_id == settings.telegram_admin_id),
        )
        session.add(user)
        await session.flush()

        prefs = UserPreference(
            user_id=user.id,
            timezone=settings.timezone,
            weather_city=settings.weather_city,
        )
        session.add(prefs)

        # Default automation rules (inactive or active)
        tz = settings.timezone
        default_rules = [
            AutomationRule(
                user_id=user.id,
                name="Morning Daily Briefing",
                rule_type="morning_briefing",
                cron_expr="0 8 * * *",
                timezone=tz,
                is_active=True,
                next_run_at=compute_next_cron("0 8 * * *", tz),
            ),
            AutomationRule(
                user_id=user.id,
                name="Evening Progress Check-in",
                rule_type="evening_checkin",
                cron_expr="0 21 * * *",
                timezone=tz,
                is_active=True,
                next_run_at=compute_next_cron("0 21 * * *", tz),
            ),
            AutomationRule(
                user_id=user.id,
                name="Sunday Weekly Report",
                rule_type="weekly_report",
                cron_expr="0 20 * * 0",
                timezone=tz,
                is_active=True,
                next_run_at=compute_next_cron("0 20 * * 0", tz),
            ),
        ]
        session.add_all(default_rules)
        await session.flush()
    else:
        changed = False
        if username is not None and user.username != username:
            user.username = username
            changed = True
        if first_name is not None and user.first_name != first_name:
            user.first_name = first_name
            changed = True
        if changed:
            await session.flush()

    return user


async def get_preferences(session: AsyncSession, *, user_id: int) -> UserPreference:
    """Return user's preferences, creating defaults if missing."""
    stmt = select(UserPreference).where(UserPreference.user_id == user_id)
    prefs = (await session.execute(stmt)).scalar_one_or_none()
    if prefs is None:
        settings = get_settings()
        prefs = UserPreference(
            user_id=user_id,
            timezone=settings.timezone,
            weather_city=settings.weather_city,
        )
        session.add(prefs)
        await session.flush()
    return prefs


async def update_preferences(
    session: AsyncSession, *, user_id: int, **updates: Any
) -> UserPreference:
    """Update allowed user preference fields."""
    prefs = await get_preferences(session, user_id=user_id)
    allowed = {
        "language",
        "timezone",
        "morning_briefing_time",
        "evening_checkin_time",
        "weather_city",
        "notifications_enabled",
    }
    for key, val in updates.items():
        if key in allowed and val is not None:
            setattr(prefs, key, val)
    await session.flush()
    return prefs


async def get_or_create_conversation(
    session: AsyncSession, *, user_id: int
) -> Conversation:
    """Return the user's primary conversation thread."""
    stmt = (
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.id.desc())
        .limit(1)
    )
    conv = (await session.execute(stmt)).scalar_one_or_none()
    if conv is None:
        conv = Conversation(user_id=user_id, title="Main LifeOS Conversation")
        session.add(conv)
        await session.flush()
    return conv


async def append_message(
    session: AsyncSession,
    *,
    user_id: int,
    conversation_id: int,
    role: str,
    content: str,
    module: str | None = None,
) -> Message:
    """Persist a chat message to history."""
    msg = Message(
        user_id=user_id,
        conversation_id=conversation_id,
        role=role,
        content=content,
        module=module,
    )
    session.add(msg)
    await session.flush()
    return msg


async def get_recent_messages(
    session: AsyncSession, *, user_id: int, conversation_id: int, limit: int = 16
) -> list[Message]:
    """Retrieve the most recent conversation messages in chronological order."""
    stmt = (
        select(Message)
        .where(
            Message.user_id == user_id,
            Message.conversation_id == conversation_id,
        )
        .order_by(Message.id.desc())
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    rows.reverse()
    return rows


async def save_memory(
    session: AsyncSession,
    *,
    user_id: int,
    content: str,
    category: str = "general",
    key: str | None = None,
) -> Memory:
    """Save or update a user-approved personal memory."""
    if key:
        stmt = select(Memory).where(
            Memory.user_id == user_id, Memory.key == key
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            existing.content = content
            existing.category = category
            await session.flush()
            return existing

    memory = Memory(
        user_id=user_id,
        category=category,
        key=key,
        content=content,
        is_approved=True,
    )
    session.add(memory)
    await session.flush()
    return memory


async def search_memories(
    session: AsyncSession, *, user_id: int, query: str | None = None, limit: int = 20
) -> list[Memory]:
    """Search saved memories by keyword or return recent memories."""
    stmt = select(Memory).where(Memory.user_id == user_id)
    if query:
        pattern = f"%{query.strip()}%"
        stmt = stmt.where(
            or_(
                Memory.content.ilike(pattern),
                Memory.category.ilike(pattern),
                Memory.key.ilike(pattern),
            )
        )
    stmt = stmt.order_by(Memory.updated_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def delete_memory(
    session: AsyncSession, *, user_id: int, memory_id: int
) -> bool:
    """Delete a specific memory owned by the user."""
    stmt = delete(Memory).where(Memory.id == memory_id, Memory.user_id == user_id)
    res = await session.execute(stmt)
    return (res.rowcount or 0) > 0


async def export_user_data(session: AsyncSession, *, user_id: int) -> dict[str, Any]:
    """Export core personal data for privacy inspection."""
    memories = await search_memories(session, user_id=user_id, limit=200)
    tasks = list(
        (await session.execute(select(Task).where(Task.user_id == user_id)))
        .scalars()
        .all()
    )
    prefs = await get_preferences(session, user_id=user_id)
    return {
        "preferences": {
            "language": prefs.language,
            "timezone": prefs.timezone,
            "weather_city": prefs.weather_city,
        },
        "memories": [
            {"id": m.id, "category": m.category, "key": m.key, "content": m.content}
            for m in memories
        ],
        "tasks_count": len(tasks),
    }


async def delete_all_user_data(session: AsyncSession, *, user_id: int) -> dict[str, int]:
    """Delete user's memories and conversation messages while preserving account shell."""
    m_res = await session.execute(delete(Memory).where(Memory.user_id == user_id))
    msg_res = await session.execute(delete(Message).where(Message.user_id == user_id))
    return {
        "memories_deleted": m_res.rowcount or 0,
        "messages_deleted": msg_res.rowcount or 0,
    }
