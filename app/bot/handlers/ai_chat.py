"""Catch-all natural-language AI chat handler."""

from aiogram import F, Router
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import LifeOSOrchestrator
from app.bot.keyboards import confirmation_keyboard
from app.database.models import User

router = Router(name="ai_chat")
_orchestrator = LifeOSOrchestrator()


@router.message(F.text)
async def handle_natural_language(
    message: Message, session: AsyncSession, db_user: User
) -> None:
    text = (message.text or "").strip()
    if not text:
        return

    result = await _orchestrator.handle_message(session, user=db_user, text=text)
    await message.answer(result.reply_text)
    for pending in result.pending_confirmations:
        await message.answer(
            f"⚠️ {pending.summary}",
            reply_markup=confirmation_keyboard(pending.id),
        )
