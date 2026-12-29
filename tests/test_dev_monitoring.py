"""Developer Assistant and website uptime monitoring tests."""

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.scheduler.jobs import process_uptime_checks
from app.services import dev_service, monitoring_service


@pytest.mark.asyncio
async def test_dev_project_and_uptime_alerts(
    db_session: AsyncSession, admin_user: User
):
    proj = await dev_service.add_project(
        db_session,
        user_id=admin_user.id,
        name="BeautyBook",
        deployment_url="https://example.com",
    )
    await dev_service.add_project_task(
        db_session,
        user_id=admin_user.id,
        project_id=proj.id,
        title="Fix booking webhook",
        priority="high",
    )
    await dev_service.save_project_error_note(
        db_session,
        user_id=admin_user.id,
        project_name="BeautyBook",
        error_text="502 Bad Gateway at /api/book",
    )

    svc = await monitoring_service.add_monitored_service(
        db_session,
        user_id=admin_user.id,
        name="BeautyBook Prod",
        url="https://example.com/health",
        project_id=proj.id,
    )

    sent_alerts: list[str] = []

    async def fake_send(tg_id: int, text: str, meta=None) -> bool:
        sent_alerts.append(text)
        return True

    # Simulate site going offline (HTTP 503)
    down_transport = httpx.MockTransport(lambda req: httpx.Response(503))
    await process_uptime_checks(db_session, fake_send, transport=down_transport)
    assert svc.last_status == "down"
    assert len(sent_alerts) == 1
    assert "Service Down" in sent_alerts[0]

    # Reset next_check_at to simulate next scheduled tick with site recovered (HTTP 200)
    svc.next_check_at = None
    await db_session.flush()
    up_transport = httpx.MockTransport(lambda req: httpx.Response(200))
    await process_uptime_checks(db_session, fake_send, transport=up_transport)
    assert svc.last_status == "up"
    assert len(sent_alerts) == 2
    assert "Recovered" in sent_alerts[1]
