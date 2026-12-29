"""Standalone background worker entrypoint for Render / production deployments."""

import asyncio
import logging
import signal

from aiogram import Bot

from app.config import get_settings
from app.database.session import dispose_engine
from app.scheduler.scheduler import create_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("lifeos.worker")


async def main() -> None:
    settings = get_settings()
    if not settings.bot_token:
        raise RuntimeError("BOT_TOKEN is required to run the background worker.")

    bot = Bot(token=settings.bot_token)
    scheduler = create_scheduler(bot)
    scheduler.start()
    logger.info("LifeOS AI background worker started (timezone=%s)", settings.timezone)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    try:
        await stop_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()
        await dispose_engine()
        logger.info("LifeOS AI background worker stopped cleanly.")


if __name__ == "__main__":
    asyncio.run(main())
