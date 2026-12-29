"""Initialize database schema (for local SQLite or quick bootstrap)."""

import asyncio

from app.database.models import Base
from app.database.session import dispose_engine, get_engine


async def init_db() -> None:
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await dispose_engine()
    print("Database tables verified/created.")


if __name__ == "__main__":
    asyncio.run(init_db())
