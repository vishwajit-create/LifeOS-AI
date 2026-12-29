"""Common commands, menu buttons, memory/privacy controls, and confirmation callbacks."""

import json

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.personal_agent import (
    build_daily_overview_data,
    format_daily_overview_text,
)
from app.agents.tools import execute_confirmed_action
from app.bot.keyboards import confirmation_keyboard, main_menu_keyboard
from app.database.models import User
from app.security.permissions import create_pending_confirmation, resolve_pending_confirmation
from app.services import user_service

router = Router(name="common")


async def _send_safe(message: Message, text: str, reply_markup=None) -> None:
    try:
        await message.answer(text, parse_mode="Markdown", reply_markup=reply_markup)
    except Exception:
        await message.answer(text, reply_markup=reply_markup)


@router.message(Command("start"))
async def cmd_start(message: Message, db_user: User) -> None:
    name = db_user.first_name or "there"
    text = (
        f"✨ *LifeOS AI*\n"
        f"_Personal AI Assistant • Online_\n\n"
        f"Hello {name}! Welcome back.\n"
        "I'm your personal AI assistant for studies, tasks, development, finances, and reminders.\n\n"
        "Tap a button below or simply message me naturally in English or Hindi!"
    )
    await _send_safe(message, text, reply_markup=main_menu_keyboard())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    text = (
        "📖 *LifeOS AI Commands*\n\n"
        "*Daily & Personal:*\n"
        "• `/today` or `/summary` — Daily schedule, tasks, finances & weather\n"
        "• `/tasks` | `/task_add <title>` | `/task_done <id>`\n"
        "• `/remember <fact>` | `/memories` — Long-term knowledge\n\n"
        "*Study Assistant:*\n"
        "• `/study` — Progress overview\n"
        "• `/study add <subject>` | `/study chapter <subject> | <title>`\n"
        "• `/study plan <subject> [days]` | `/study note <title> | <content>`\n"
        "• `/study exam <title> | <YYYY-MM-DD HH:MM>`\n\n"
        "*Developer Assistant:*\n"
        "• `/dev` — Projects & uptime dashboard\n"
        "• `/dev add <name> [url]` | `/dev monitor <name> <url>` | `/dev status`\n"
        "• `/dev task <project> | <title>` | `/dev github <owner/repo>`\n\n"
        "*Money Manager:*\n"
        "• `/expense <amount> <category> [note]` | `/income <amount> <source>`\n"
        "• `/lent <amount> <person>` | `/borrowed <amount> <person>`\n"
        "• `/budget <amount> [category]` | `/balance` | `/monthly_report`\n\n"
        "*Reminders & Calendar:*\n"
        "• `/remind <YYYY-MM-DD HH:MM> | <title>` or natural language!\n"
        "• `/reminders` | `/calendar` | `/event_add <YYYY-MM-DD HH:MM> | <title>`\n\n"
        "*Privacy:* `/privacy`, `/export_data`, `/delete_data`"
    )
    await _send_safe(message, text, reply_markup=main_menu_keyboard())


@router.message(Command("today", "summary", "plan"))
@router.message(F.text == "My Day")
async def cmd_today(message: Message, session: AsyncSession, db_user: User) -> None:
    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    data = await build_daily_overview_data(
        session,
        user_id=db_user.id,
        tz_name=prefs.timezone,
        weather_city=prefs.weather_city,
        include_weather=True,
    )
    await _send_safe(message, format_daily_overview_text(data))


@router.message(F.text == "Ask AI")
async def btn_ask_ai(message: Message) -> None:
    await message.answer(
        "🤖 Ask me anything in English or Hindi!\n"
        "Examples:\n"
        "• \"Tomorrow at 7 AM remind me to study DBMS, and at 9 PM ask if I completed it.\"\n"
        "• \"I spent ₹80 on lunch today.\"\n"
        "• \"Explain DBMS normalization in Hindi.\""
    )


@router.message(Command("remember", "save"))
async def cmd_remember(message: Message, session: AsyncSession, db_user: User) -> None:
    raw = (message.text or "").split(maxsplit=1)
    if len(raw) < 2 or not raw[1].strip():
        await message.answer("Usage: `/remember <fact or preference to save>`")
        return
    mem = await user_service.save_memory(
        session, user_id=db_user.id, content=raw[1].strip(), category="user_note"
    )
    await message.answer(f"🧠 Saved to memory [#{mem.id}]: {mem.content}")


@router.message(Command("memories"))
async def cmd_memories(message: Message, session: AsyncSession, db_user: User) -> None:
    mems = await user_service.search_memories(session, user_id=db_user.id, limit=20)
    if not mems:
        await message.answer("🧠 No saved memories yet. Use `/remember <text>`.")
        return
    lines = ["🧠 *Saved Memories:*"]
    for m in mems:
        lines.append(f"• [{m.id}] ({m.category}) {m.content}")
    await _send_safe(message, "\n".join(lines))


@router.message(Command("privacy"))
async def cmd_privacy(message: Message) -> None:
    await message.answer(
        "🔐 *Privacy Controls*\n"
        "• `/memories` — Inspect saved memories\n"
        "• `/export_data` — Export your stored personal summary\n"
        "• `/delete_data` — Request deletion of memories & chat history"
    )


@router.message(Command("export_data"))
async def cmd_export_data(message: Message, session: AsyncSession, db_user: User) -> None:
    data = await user_service.export_user_data(session, user_id=db_user.id)
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    await message.answer(f"📦 *Your Exported Data:*\n```json\n{payload[:3500]}\n```", parse_mode="Markdown")


@router.message(Command("delete_data"))
async def cmd_delete_data(message: Message, session: AsyncSession, db_user: User) -> None:
    pending = await create_pending_confirmation(
        session,
        user_id=db_user.id,
        action_type="delete_all_user_data",
        payload={},
        summary="Delete all saved memories and chat conversation history?",
    )
    await message.answer(
        f"⚠️ {pending.summary}",
        reply_markup=confirmation_keyboard(pending.id),
    )


@router.callback_query(F.data.startswith("confirm:"))
async def cb_confirmation(
    callback: CallbackQuery, session: AsyncSession, db_user: User
) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer("Invalid confirmation payload.")
        return
    _, decision, raw_id = parts
    try:
        conf_id = int(raw_id)
    except ValueError:
        await callback.answer("Invalid ID.")
        return

    prefs = await user_service.get_preferences(session, user_id=db_user.id)
    if decision == "approve":
        res = await execute_confirmed_action(
            session,
            user_id=db_user.id,
            confirmation_id=conf_id,
            tz_name=prefs.timezone,
            weather_city=prefs.weather_city,
        )
        if "error" in res:
            await callback.message.edit_text(f"❌ {res['error']}")
        else:
            await callback.message.edit_text(
                f"✅ Confirmed & executed `{res['action']}`.\nResult: {res['result']}"
            )
    else:
        await resolve_pending_confirmation(
            session, user_id=db_user.id, confirmation_id=conf_id, decision="rejected"
        )
        await callback.message.edit_text("❌ Action cancelled.")
    await callback.answer()


@router.callback_query(F.data.startswith("checkin:"))
async def cb_checkin(
    callback: CallbackQuery, session: AsyncSession, db_user: User
) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer()
        return
    _, status, rem_id = parts
    conv = await user_service.get_or_create_conversation(session, user_id=db_user.id)
    msg = (
        f"Completed reminder #{rem_id}"
        if status == "done"
        else f"Skipped / postponed reminder #{rem_id}"
    )
    await user_service.append_message(
        session,
        user_id=db_user.id,
        conversation_id=conv.id,
        role="user",
        content=msg,
        module="reminder",
    )
    reply = "✅ Great job! Logged completion." if status == "done" else "📝 Noted—keep pushing!"
    await callback.message.edit_text(f"{callback.message.text}\n\n{reply}")
    await callback.answer()
