"""Bot middlewares package."""

from app.bot.middlewares.auth import AuthAndContextMiddleware

__all__ = ["AuthAndContextMiddleware"]
