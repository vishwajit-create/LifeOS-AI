"""APScheduler setup driving persistent database-backed background jobs."""

import logging
from typing import Any

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.config import get_settings
from app.database.session import get_db_session
from app.scheduler.jobs import (
    process_due_automations,
    process_due_calendar_events,
    process_due_reminders,
    process_uptime_checks,
)

logger = logging.getLogger(__name__)


async def _make_telegram_sender(bot: Bot):
    async def send_fn(telegram_id: int, text: str, metadata: Any | None = None) -> bool:
        reply_markup = None
        if isinstance(metadata, dict) and metadata.get("requires_checkin"):
            rem_id = metadata.get("reminder_id")
            reply_markup = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="✅ Completed",
                            callback_data=f"checkin:done:{rem_id}",
                        ),
                        InlineKeyboardButton(
                            text="❌ Not yet",
                            callback_data=f"checkin:skip:{rem_id}",
                        ),
                    ]
                ]
            )
        try:
            await bot.send_message(
                chat_id=telegram_id,
                text=text,
                parse_mode="Markdown",
                reply_markup=reply_markup,
            )
            return True
        except Exception:
            # Retry without Markdown in case user text contains unescaped characters
            try:
                await bot.send_message(
                    chat_id=telegram_id, text=text, reply_markup=reply_markup
                )
                return True
            except Exception as exc:
                logger.exception("Failed sending Telegram notification: %s", exc)
                return False

    return send_fn


async def run_scheduler_tick(bot: Bot) -> None:
    """Single tick executing all due persistent jobs."""
    send_fn = await _make_telegram_sender(bot)
    async with get_db_session() as session:
        rem_count = await process_due_reminders(session, send_fn)
        cal_count = await process_due_calendar_events(session, send_fn)
        auto_count = await process_due_automations(session, send_fn)
        up_count = await process_uptime_checks(session, send_fn)
        if rem_count or cal_count or auto_count or up_count:
            logger.info(
                "Scheduler tick: reminders=%d calendar=%d automations=%d uptime=%d",
                rem_count,
                cal_count,
                auto_count,
                up_count,
            )


def create_scheduler(bot: Bot) -> AsyncIOScheduler:
    """Create configured APScheduler instance."""
    settings = get_settings()
    scheduler = AsyncIOScheduler(timezone=settings.default_tz)
    scheduler.add_job(
        run_scheduler_tick,
        trigger="interval",
        seconds=20,
        args=[bot],
        id="lifeos_persistent_tick",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    return scheduler
