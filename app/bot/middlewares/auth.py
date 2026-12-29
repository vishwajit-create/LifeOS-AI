"""aiogram v3 middlewares for authentication, rate limiting, and DB session injection."""

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.config import get_settings
from app.database.session import get_db_session
from app.security.auth import RateLimiter, is_authorized_telegram_user
from app.services import user_service

logger = logging.getLogger(__name__)


class AuthAndContextMiddleware(BaseMiddleware):
    """Verify Telegram admin identity, enforce rate limits, and inject DB session + user."""

    def __init__(self) -> None:
        super().__init__()
        self.rate_limiter = RateLimiter(get_settings().rate_limit_per_minute)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        from_user = getattr(event, "from_user", None)
        tg_id = from_user.id if from_user else None

        if not is_authorized_telegram_user(tg_id):
            logger.warning("Blocked unauthorized Telegram user: %s", tg_id)
            if isinstance(event, Message):
                await event.answer(
                    "⛔ Access denied. This LifeOS AI instance is private."
                )
            elif isinstance(event, CallbackQuery):
                await event.answer("⛔ Access denied.", show_alert=True)
            return None

        if not await self.rate_limiter.allow(tg_id):
            if isinstance(event, Message):
                await event.answer("⏳ Rate limit reached. Please wait a moment.")
            elif isinstance(event, CallbackQuery):
                await event.answer("⏳ Too many requests.", show_alert=True)
            return None

        async with get_db_session() as session:
            db_user = await user_service.get_or_create_user(
                session,
                telegram_id=tg_id,
                username=getattr(from_user, "username", None),
                first_name=getattr(from_user, "first_name", None),
                last_name=getattr(from_user, "last_name", None),
            )
            data["session"] = session
            data["db_user"] = db_user
            return await handler(event, data)
