"""Study Assistant Telegram handlers."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import LifeOSOrchestrator
from app.agents.study_agent import format_study_plan_text, get_formatted_progress
from app.bot.keyboards import confirmation_keyboard
from app.database.models import User
from app.services import study_service, user_service
from app.services.timezone_utils import format_user_dt, parse_user_datetime

router = Router(name="study")
_orchestrator = LifeOSOrchestrator()


@router.message(F.text == "Study")
async def btn_study(message: Message, session: AsyncSession, db_user: User) -> None:
    text = await get_formatted_progress(session, user_id=db_user.id)
    text += (
        "\n\n*Quick commands:*\n"
        "• `/study add <subject>`\n"
        "• `/study chapter <subject> | <chapter title>`\n"
        "• `/study plan <subject> [days]`\n"
        "• `/study exam <title> | <YYYY-MM-DD HH:MM>`\n"
        "• Or ask naturally: _\"Explain normalization in Hindi\"_"
    )
    await message.answer(text, parse_mode="Markdown")


@router.message(Command("study"))
async def cmd_study(message: Message, session: AsyncSession, db_user: User) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await btn_study(message, session, db_user)
        return

    arg = parts[1].strip()
    lower = arg.lower()
    prefs = await user_service.get_preferences(session, user_id=db_user.id)

    if lower.startswith("add "):
        name = arg[4:].strip()
        subj = await study_service.add_subject(session, user_id=db_user.id, name=name)
        await message.answer(f"📚 Added subject [#{subj.id}]: *{subj.name}*", parse_mode="Markdown")
        return

    if lower.startswith("chapter ") and "|" in arg:
        sub_name, ch_title = [p.strip() for p in arg[8:].split("|", maxsplit=1)]
        subj = await study_service.get_subject_by_name(
            session, user_id=db_user.id, name=sub_name
        )
        if subj is None:
            subj = await study_service.add_subject(
                session, user_id=db_user.id, name=sub_name
            )
        ch = await study_service.add_chapter(
            session, user_id=db_user.id, subject_id=subj.id, title=ch_title
        )
        await message.answer(f"📖 Added chapter [#{ch.id}] to *{subj.name}*: {ch.title}", parse_mode="Markdown")
        return

    if lower.startswith("done "):
        raw_id = arg[5:].strip()
        if raw_id.isdigit():
            ch = await study_service.complete_chapter(
                session, user_id=db_user.id, chapter_id=int(raw_id)
            )
            await message.answer("✅ Chapter marked complete!" if ch else "❌ Chapter not found.")
            return

    if lower.startswith("plan"):
        tokens = arg[4:].strip().split()
        days = 7
        subj_name = None
        if tokens:
            if tokens[-1].isdigit():
                days = int(tokens[-1])
                subj_name = " ".join(tokens[:-1]) or None
            else:
                subj_name = " ".join(tokens)
        plan = await study_service.build_dynamic_study_plan(
            session,
            user_id=db_user.id,
            subject_name=subj_name,
            days=days,
            tz_name=prefs.timezone,
        )
        await message.answer(format_study_plan_text(plan), parse_mode="Markdown")
        return

    if lower.startswith("note ") and "|" in arg:
        title, content = [p.strip() for p in arg[5:].split("|", maxsplit=1)]
        note = await study_service.save_note(
            session, user_id=db_user.id, title=title, content=content
        )
        await message.answer(f"📝 Saved note [#{note.id}]: *{note.title}*", parse_mode="Markdown")
        return

    if lower.startswith("exam ") and "|" in arg:
        title, when_str = [p.strip() for p in arg[5:].split("|", maxsplit=1)]
        try:
            exam_dt = parse_user_datetime(when_str, prefs.timezone)
        except ValueError:
            await message.answer("Use format: `/study exam DBMS Midsem | 2026-05-10 09:30`")
            return
        ex = await study_service.add_exam(
            session, user_id=db_user.id, title=title, exam_at=exam_dt
        )
        await message.answer(
            f"🎓 Exam saved [#{ex.id}]: *{ex.title}* on {format_user_dt(ex.exam_at, prefs.timezone)}",
            parse_mode="Markdown",
        )
        return

    if lower == "progress":
        await message.answer(
            await get_formatted_progress(session, user_id=db_user.id),
            parse_mode="Markdown",
        )
        return

    # Fallback: route complex study prompt (explanations, MCQs, viva) through AI orchestrator
    result = await _orchestrator.handle_message(session, user=db_user, text=arg)
    await message.answer(result.reply_text)
    for pending in result.pending_confirmations:
        await message.answer(
            f"⚠️ {pending.summary}",
            reply_markup=confirmation_keyboard(pending.id),
        )
