"""AI orchestrator, tool-calling, permission gate, and memory persistence tests."""

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import LifeOSOrchestrator
from app.agents.tools import execute_confirmed_action, execute_tool_call
from app.database.models import AgentAction, User
from app.services import user_service


class _FakeCompletions:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses.pop(0)


class _FakeOpenAIClient:
    def __init__(self, responses):
        self.chat = SimpleNamespace(completions=_FakeCompletions(responses))


@pytest.mark.asyncio
async def test_orchestrator_tool_calling_and_memory(
    db_session: AsyncSession, admin_user: User
):
    first_resp = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content="",
                    tool_calls=[
                        SimpleNamespace(
                            id="tc_1",
                            function=SimpleNamespace(
                                name="save_memory",
                                arguments=json.dumps(
                                    {
                                        "content": "Prefers DBMS revision at 7 AM",
                                        "category": "study",
                                    }
                                ),
                            ),
                        )
                    ],
                )
            )
        ]
    )
    second_resp = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content="Got it! I saved that you prefer DBMS revision at 7 AM.",
                    tool_calls=None,
                )
            )
        ]
    )

    orch = LifeOSOrchestrator(client=_FakeOpenAIClient([first_resp, second_resp]))
    result = await orch.handle_message(
        db_session, user=admin_user, text="Remember I prefer DBMS revision at 7 AM"
    )

    assert "saved" in result.reply_text.lower()
    assert result.tools_used == ["save_memory"]

    mems = await user_service.search_memories(
        db_session, user_id=admin_user.id, query="DBMS"
    )
    assert len(mems) == 1
    assert "7 AM" in mems[0].content


@pytest.mark.asyncio
async def test_forbidden_tool_is_blocked_and_audited(
    db_session: AsyncSession, admin_user: User
):
    res, pending = await execute_tool_call(
        db_session,
        user_id=admin_user.id,
        tz_name="Asia/Kolkata",
        weather_city="New Delhi",
        tool_name="run_shell_command",
        arguments={"cmd": "rm -rf /"},
    )
    assert pending is None
    assert "not permitted" in res["error"]

    actions = list(
        (
            await db_session.execute(
                select(AgentAction).where(AgentAction.user_id == admin_user.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(actions) == 1
    assert actions[0].status == "blocked"


@pytest.mark.asyncio
async def test_confirmation_required_before_delete_memory(
    db_session: AsyncSession, admin_user: User
):
    mem = await user_service.save_memory(
        db_session, user_id=admin_user.id, content="Delete me after confirm"
    )
    res, pending = await execute_tool_call(
        db_session,
        user_id=admin_user.id,
        tz_name="Asia/Kolkata",
        weather_city="New Delhi",
        tool_name="delete_memory",
        arguments={"memory_id": mem.id},
    )
    assert res["status"] == "confirmation_required"
    assert pending is not None

    # Still exists before approval
    assert len(await user_service.search_memories(db_session, user_id=admin_user.id)) == 1

    # Execute after approval
    approved = await execute_confirmed_action(
        db_session,
        user_id=admin_user.id,
        confirmation_id=pending.id,
        tz_name="Asia/Kolkata",
    )
    assert approved["status"] == "approved"
    assert approved["result"]["deleted"] is True
    assert len(await user_service.search_memories(db_session, user_id=admin_user.id)) == 0
