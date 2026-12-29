"""Security, Telegram authorization, webhook secret, and rate limiter tests."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.security.auth import (
    RateLimiter,
    is_authorized_telegram_user,
    verify_webhook_secret,
)


def test_unauthorized_telegram_user_rejected():
    assert is_authorized_telegram_user(999000111) is True
    assert is_authorized_telegram_user(111222333) is False
    assert is_authorized_telegram_user(None) is False


def test_webhook_secret_verification():
    assert verify_webhook_secret("test-webhook-secret") is True
    assert verify_webhook_secret("wrong-secret") is False
    assert verify_webhook_secret(None) is False


@pytest.mark.asyncio
async def test_rate_limiter_enforces_limit():
    limiter = RateLimiter(max_per_minute=3)
    assert await limiter.allow(42) is True
    assert await limiter.allow(42) is True
    assert await limiter.allow(42) is True
    assert await limiter.allow(42) is False


def test_fastapi_health_and_webhook_auth():
    app = create_app()
    with TestClient(app) as client:
        res = client.get("/health")
        assert res.status_code == 200
        assert res.json()["status"] in ("ok", "degraded")

        bad = client.post(
            "/webhook/telegram",
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        )
        assert bad.status_code == 403


def test_health_degraded_when_database_unavailable(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://bad:bad@127.0.0.1:1/bad")
    from app.config import get_settings
    from app.database.session import reset_engine

    get_settings.cache_clear()
    reset_engine()

    app = create_app()
    with TestClient(app) as client:
        res = client.get("/health")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "degraded"
        assert body["database"].startswith("error:")

