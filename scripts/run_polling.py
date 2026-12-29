"""Run Telegram bot polling + background scheduler together for local development."""

import asyncio
import logging

from app.bot import create_bot_and_dispatcher
from app.database.models import Base
from app.database.session import dispose_engine, get_engine
from app.scheduler import create_scheduler

logging.basicConfig(level=logging.INFO)


async def main() -> None:
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    bot, dp = create_bot_and_dispatcher()
    if bot is None:
        raise SystemExit("Set BOT_TOKEN in .env before starting polling.")

    scheduler = create_scheduler(bot)
    scheduler.start()
    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
