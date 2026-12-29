"""Telegram identity verification, webhook secret validation, and rate limiting."""

import hmac
import time
from collections import defaultdict, deque

from app.config import get_settings


def is_authorized_telegram_user(telegram_id: int | None) -> bool:
    """Allow only the configured Telegram admin user ID."""
    if telegram_id is None:
        return False
    settings = get_settings()
    if settings.telegram_admin_id <= 0:
        return False
    return telegram_id == settings.telegram_admin_id


def verify_webhook_secret(header_token: str | None) -> bool:
    """Verify Telegram X-Telegram-Bot-Api-Secret-Token using constant-time comparison."""
    settings = get_settings()
    if not header_token or not settings.webhook_secret:
        return False
    return hmac.compare_digest(header_token, settings.webhook_secret)


class RateLimiter:
    """Sliding-window rate limiter with optional Redis backing."""

    def __init__(self, max_per_minute: int = 30) -> None:
        self.max_per_minute = max(1, max_per_minute)
        self._buckets: dict[int, deque[float]] = defaultdict(deque)
        self._redis = None

    async def _get_redis(self):
        settings = get_settings()
        if not settings.redis_url:
            return None
        if self._redis is None:
            try:
                import redis.asyncio as aioredis

                self._redis = aioredis.from_url(settings.redis_url, decode_responses=True)
            except Exception:
                self._redis = False
        return self._redis if self._redis is not False else None

    async def allow(self, user_id: int) -> bool:
        """Return True if the user is within the per-minute request limit."""
        client = await self._get_redis()
        if client is not None:
            key = f"lifeos:ratelimit:{user_id}:{int(time.time() // 60)}"
            try:
                count = await client.incr(key)
                if count == 1:
                    await client.expire(key, 65)
                return count <= self.max_per_minute
            except Exception:
                pass

        now = time.monotonic()
        bucket = self._buckets[user_id]
        cutoff = now - 60.0
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_per_minute:
            return False
        bucket.append(now)
        return True
