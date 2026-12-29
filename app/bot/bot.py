"""Telegram Bot and Dispatcher factory."""

from aiogram import Bot, Dispatcher

from app.bot.handlers import register_routers
from app.bot.middlewares import AuthAndContextMiddleware
from app.config import get_settings


def create_bot_and_dispatcher() -> tuple[Bot | None, Dispatcher]:
    """Instantiate Bot (if token configured) and Dispatcher with auth middleware."""
    settings = get_settings()
    dp = Dispatcher()
    auth_mw = AuthAndContextMiddleware()
    dp.message.middleware(auth_mw)
    dp.callback_query.middleware(auth_mw)
    register_routers(dp)

    bot = Bot(token=settings.bot_token) if settings.bot_token else None
    return bot, dp
