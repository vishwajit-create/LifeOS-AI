"""Website and API uptime monitoring service."""

import time
from datetime import timedelta
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import MonitoredService, MonitoringLog
from app.services.timezone_utils import utc_now


def _validate_http_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid HTTP/HTTPS URL: {url!r}")
    return url.strip()


async def add_monitored_service(
    session: AsyncSession,
    *,
    user_id: int,
    name: str,
    url: str,
    project_id: int | None = None,
    expected_status: int = 200,
    interval_seconds: int = 300,
) -> MonitoredService:
    """Register a URL for uptime monitoring."""
    clean_url = _validate_http_url(url)
    svc = MonitoredService(
        user_id=user_id,
        project_id=project_id,
        name=name.strip(),
        url=clean_url,
        expected_status=expected_status,
        interval_seconds=max(60, interval_seconds),
        is_active=True,
        next_check_at=utc_now(),
    )
    session.add(svc)
    await session.flush()
    return svc


async def list_monitored_services(
    session: AsyncSession, *, user_id: int
) -> list[MonitoredService]:
    """List all monitored endpoints for a user."""
    stmt = select(MonitoredService).where(MonitoredService.user_id == user_id)
    return list((await session.execute(stmt)).scalars().all())


async def get_due_monitored_services(session: AsyncSession) -> list[MonitoredService]:
    """Return active services due for a health check."""
    now = utc_now()
    stmt = select(MonitoredService).where(
        MonitoredService.is_active.is_(True),
        (MonitoredService.next_check_at.is_(None))
        | (MonitoredService.next_check_at <= now),
    )
    return list((await session.execute(stmt)).scalars().all())


async def check_service_health(
    session: AsyncSession,
    service: MonitoredService,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict:
    """Run an HTTP health check, log result, and indicate state transitions (down/recovered)."""
    started = time.perf_counter()
    status_code: int | None = None
    error_message: str | None = None
    is_up = False

    try:
        async with httpx.AsyncClient(
            timeout=10.0, follow_redirects=True, transport=transport
        ) as client:
            resp = await client.get(service.url)
            status_code = resp.status_code
            is_up = status_code == service.expected_status or (
                service.expected_status == 200 and 200 <= status_code < 400
            )
            if not is_up:
                error_message = f"Unexpected HTTP status {status_code}"
    except Exception as exc:
        error_message = str(exc)
        is_up = False

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    prev_status = service.last_status
    now = utc_now()

    service.last_checked_at = now
    service.next_check_at = now + timedelta(seconds=service.interval_seconds)

    state_changed_to: str | None = None
    if is_up:
        if prev_status == "down":
            state_changed_to = "recovered"
        service.last_status = "up"
        service.consecutive_failures = 0
    else:
        service.consecutive_failures += 1
        if prev_status != "down":
            state_changed_to = "down"
        service.last_status = "down"

    log = MonitoringLog(
        user_id=service.user_id,
        service_id=service.id,
        status_code=status_code,
        response_ms=elapsed_ms,
        is_up=is_up,
        error_message=error_message,
        checked_at=now,
    )
    session.add(log)
    await session.flush()

    return {
        "service_id": service.id,
        "name": service.name,
        "url": service.url,
        "is_up": is_up,
        "status_code": status_code,
        "response_ms": elapsed_ms,
        "error": error_message,
        "state_changed_to": state_changed_to,
    }
