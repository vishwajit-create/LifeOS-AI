"""Healthcheck and readiness endpoints."""

from fastapi import APIRouter
from sqlalchemy import text

from app.config import get_settings
from app.database.session import get_db_session

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check() -> dict:
    """Verify FastAPI service and database connectivity."""
    settings = get_settings()
    db_status = "ok"
    try:
        async with get_db_session() as session:
            await session.execute(text("SELECT 1"))
    except Exception as exc:
        db_status = f"error: {exc}"

    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "environment": settings.environment,
        "bot_mode": settings.bot_mode,
        "database": db_status,
    }
