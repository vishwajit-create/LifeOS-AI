"""Register Telegram webhook URL with secret token."""

import asyncio

from aiogram import Bot

from app.config import get_settings


async def main() -> None:
    settings = get_settings()
    if not settings.bot_token or not settings.webhook_url:
        raise SystemExit("BOT_TOKEN and WEBHOOK_BASE_URL must be configured in .env")
    bot = Bot(token=settings.bot_token)
    try:
        await bot.set_webhook(
            url=settings.webhook_url,
            secret_token=settings.webhook_secret,
            drop_pending_updates=False,
        )
        info = await bot.get_webhook_info()
        print(f"Webhook set: {info.url} (pending={info.pending_update_count})")
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
