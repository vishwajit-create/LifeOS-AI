"""FastAPI entrypoint supporting webhook mode (prod) and polling/dev lifespan."""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import health_router, webhook_router
from app.bot import create_bot_and_dispatcher
from app.config import get_settings
from app.database.session import dispose_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("lifeos.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    bot, dp = create_bot_and_dispatcher()
    app.state.bot = bot
    app.state.dp = dp
    polling_task: asyncio.Task | None = None

    if bot is not None:
        if settings.bot_mode == "webhook" and settings.webhook_url:
            await bot.set_webhook(
                url=settings.webhook_url,
                secret_token=settings.webhook_secret,
                drop_pending_updates=False,
            )
            logger.info("Telegram webhook configured at %s", settings.webhook_url)
        elif settings.bot_mode == "polling" and settings.environment != "test":
            polling_task = asyncio.create_task(
                dp.start_polling(bot, handle_signals=False)
            )
            logger.info("Telegram polling started inside FastAPI lifespan")

    try:
        yield
    finally:
        if polling_task is not None:
            polling_task.cancel()
            try:
                await polling_task
            except asyncio.CancelledError:
                pass
        if bot is not None:
            await bot.session.close()
        await dispose_engine()


def create_app() -> FastAPI:
    """Create configured FastAPI application."""
    application = FastAPI(
        title="LifeOS AI",
        description="Personal Daily-Life AI Assistant Backend",
        version="1.0.0",
        lifespan=lifespan,
    )
    application.include_router(health_router)
    application.include_router(webhook_router)
    return application


app = create_app()
