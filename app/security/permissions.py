"""AI tool permission matrix, pending confirmations, and audit logging."""

from datetime import timedelta
from enum import Enum
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import utc_now
from app.database.models import AgentAction, PendingConfirmation


class PermissionTier(str, Enum):
    READ = "read"
    WRITE = "write"
    CONFIRM_REQUIRED = "confirm_required"
    FORBIDDEN = "forbidden"


TOOL_PERMISSIONS: dict[str, PermissionTier] = {
    # Personal & Memories
    "save_memory": PermissionTier.WRITE,
    "search_memories": PermissionTier.READ,
    "delete_memory": PermissionTier.CONFIRM_REQUIRED,
    "get_daily_overview": PermissionTier.READ,
    # Tasks
    "create_task": PermissionTier.WRITE,
    "list_tasks": PermissionTier.READ,
    "update_task": PermissionTier.WRITE,
    "complete_task": PermissionTier.WRITE,
    "delete_task": PermissionTier.CONFIRM_REQUIRED,
    # Study
    "add_subject": PermissionTier.WRITE,
    "add_chapter": PermissionTier.WRITE,
    "complete_chapter": PermissionTier.WRITE,
    "list_study_progress": PermissionTier.READ,
    "save_study_note": PermissionTier.WRITE,
    "add_exam": PermissionTier.WRITE,
    "generate_study_plan": PermissionTier.READ,
    "generate_quiz": PermissionTier.READ,
    # Developer
    "add_project": PermissionTier.WRITE,
    "add_project_task": PermissionTier.WRITE,
    "list_projects": PermissionTier.READ,
    "list_project_tasks": PermissionTier.READ,
    "save_project_error": PermissionTier.WRITE,
    "add_monitored_service": PermissionTier.WRITE,
    "check_service_health": PermissionTier.READ,
    "fetch_github_repo": PermissionTier.READ,
    # Finance
    "record_expense": PermissionTier.WRITE,
    "record_income": PermissionTier.WRITE,
    "record_lent_borrowed": PermissionTier.WRITE,
    "settle_lent_borrowed": PermissionTier.CONFIRM_REQUIRED,
    "set_budget": PermissionTier.WRITE,
    "update_expense": PermissionTier.CONFIRM_REQUIRED,
    "delete_expense": PermissionTier.CONFIRM_REQUIRED,
    "get_balance_report": PermissionTier.READ,
    "get_monthly_report": PermissionTier.READ,
    # Reminders & Calendar
    "create_reminder": PermissionTier.WRITE,
    "list_reminders": PermissionTier.READ,
    "cancel_reminder": PermissionTier.CONFIRM_REQUIRED,
    "create_calendar_event": PermissionTier.WRITE,
    "list_calendar_events": PermissionTier.READ,
    "delete_calendar_event": PermissionTier.CONFIRM_REQUIRED,
    # Automation & Privacy
    "upsert_automation_rule": PermissionTier.WRITE,
    "list_automation_rules": PermissionTier.READ,
    "delete_all_user_data": PermissionTier.CONFIRM_REQUIRED,
}


def check_tool_permission(tool_name: str) -> PermissionTier:
    """Return permission tier for a tool; unknown tools are FORBIDDEN."""
    return TOOL_PERMISSIONS.get(tool_name, PermissionTier.FORBIDDEN)


async def log_agent_action(
    session: AsyncSession,
    *,
    user_id: int,
    agent_name: str,
    tool_name: str,
    arguments: dict[str, Any],
    status: str,
    result_summary: str | None = None,
) -> AgentAction:
    """Record every AI tool call attempt in agent_actions."""
    action = AgentAction(
        user_id=user_id,
        agent_name=agent_name,
        tool_name=tool_name,
        arguments_json=arguments,
        status=status,
        result_summary=result_summary[:2000] if result_summary else None,
    )
    session.add(action)
    await session.flush()
    return action


async def create_pending_confirmation(
    session: AsyncSession,
    *,
    user_id: int,
    action_type: str,
    payload: dict[str, Any],
    summary: str,
    ttl_minutes: int = 15,
) -> PendingConfirmation:
    """Store an action awaiting explicit Telegram button approval."""
    item = PendingConfirmation(
        user_id=user_id,
        action_type=action_type,
        payload_json=payload,
        summary=summary,
        status="pending",
        expires_at=utc_now() + timedelta(minutes=ttl_minutes),
    )
    session.add(item)
    await session.flush()
    return item


async def get_pending_confirmation(
    session: AsyncSession, *, user_id: int, confirmation_id: int
) -> PendingConfirmation | None:
    """Fetch a pending confirmation scoped to the user."""
    stmt = select(PendingConfirmation).where(
        PendingConfirmation.id == confirmation_id,
        PendingConfirmation.user_id == user_id,
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def resolve_pending_confirmation(
    session: AsyncSession,
    *,
    user_id: int,
    confirmation_id: int,
    decision: str,
) -> PendingConfirmation | None:
    """Mark a pending confirmation as approved, rejected, or expired."""
    item = await get_pending_confirmation(
        session, user_id=user_id, confirmation_id=confirmation_id
    )
    if item is None or item.status != "pending":
        return None
    if item.expires_at and item.expires_at < utc_now():
        item.status = "expired"
        await session.flush()
        return item
    item.status = decision
    await session.flush()
    return item
