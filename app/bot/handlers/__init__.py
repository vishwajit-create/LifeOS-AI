"""Bot router registration."""

from aiogram import Dispatcher

from app.bot.handlers import ai_chat, common, developer, finance, reminders, study, tasks


def register_routers(dp: Dispatcher) -> None:
    """Register all feature routers in priority order (catch-all AI chat last)."""
    for r in (
        common.router,
        tasks.router,
        study.router,
        developer.router,
        finance.router,
        reminders.router,
        ai_chat.router,
    ):
        r._parent_router = None
        dp.include_router(r)
