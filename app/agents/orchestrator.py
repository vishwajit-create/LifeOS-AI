"""Central AI Orchestrator with OpenAI tool calling, memory context, and confirmation handoff."""

import json
from dataclasses import dataclass, field
from typing import Any

from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.developer_agent import DEV_INSTRUCTIONS
from app.agents.finance_agent import FINANCE_INSTRUCTIONS
from app.agents.personal_agent import PERSONAL_INSTRUCTIONS
from app.agents.reminder_agent import REMINDER_INSTRUCTIONS
from app.agents.study_agent import STUDY_INSTRUCTIONS
from app.agents.tools import TOOLS_SCHEMA, execute_tool_call
from app.config import get_settings
from app.database.models import PendingConfirmation, User
from app.services import user_service
from app.services.timezone_utils import to_user_tz, utc_now


@dataclass
class OrchestratorResult:
    """Response from the central AI orchestrator."""

    reply_text: str
    pending_confirmations: list[PendingConfirmation] = field(default_factory=list)
    tools_used: list[str] = field(default_factory=list)


class LifeOSOrchestrator:
    """Central AI orchestrator coordinating all five LifeOS modules."""

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def _get_client(self) -> Any | None:
        if self._client is not None:
            return self._client
        settings = get_settings()
        if not settings.openai_api_key or settings.openai_api_key.startswith("sk-your"):
            return None
        self._client = AsyncOpenAI(api_key=settings.openai_api_key)
        return self._client

    def _build_system_prompt(
        self, *, tz_name: str, language: str, memories_text: str
    ) -> str:
        now_local = to_user_tz(utc_now(), tz_name).strftime("%Y-%m-%d %H:%M %Z (%A)")
        return (
            "You are LifeOS AI, a personal daily-life assistant on Telegram.\n"
            f"Current local time: {now_local} (Timezone: {tz_name}).\n"
            f"Language preference: {language} (respond in Hindi/Hinglish if user writes in Hindi, else English).\n\n"
            "Specialized modules:\n"
            f"1. {PERSONAL_INSTRUCTIONS}\n"
            f"2. {STUDY_INSTRUCTIONS}\n"
            f"3. {DEV_INSTRUCTIONS}\n"
            f"4. {FINANCE_INSTRUCTIONS}\n"
            f"5. {REMINDER_INSTRUCTIONS}\n\n"
            "Strict Rules:\n"
            "- Use the provided tools for all database reads/writes and scheduling.\n"
            "- Never invent IDs or claim an item was saved unless the tool succeeded.\n"
            "- When passing datetimes to tools, format them as 'YYYY-MM-DD HH:MM' in the user's local timezone.\n"
            "- If a tool returns status='confirmation_required', inform the user and wait for their button approval.\n"
            "- If amount, time, or intent is ambiguous, ask a brief clarifying question.\n"
            f"\nSaved User Memories:\n{memories_text}"
        )

    async def handle_message(
        self,
        session: AsyncSession,
        *,
        user: User,
        text: str,
    ) -> OrchestratorResult:
        """Process a natural-language user message with history, memories, and tool calls."""
        prefs = await user_service.get_preferences(session, user_id=user.id)
        conv = await user_service.get_or_create_conversation(session, user_id=user.id)
        await user_service.append_message(
            session, user_id=user.id, conversation_id=conv.id, role="user", content=text
        )

        client = self._get_client()
        if client is None:
            fallback = (
                "AI reasoning requires `OPENAI_API_KEY` in `.env`, "
                "but all structured commands work right now:\n"
                "• `/today` — Daily overview\n"
                "• `/tasks` — Manage tasks\n"
                "• `/remind` — Schedule reminders\n"
                "• `/study` — Subjects, plans & progress\n"
                "• `/expense` / `/income` / `/balance` — Money manager\n"
                "• `/dev` — Projects & uptime monitoring"
            )
            await user_service.append_message(
                session,
                user_id=user.id,
                conversation_id=conv.id,
                role="assistant",
                content=fallback,
            )
            return OrchestratorResult(reply_text=fallback)

        memories = await user_service.search_memories(session, user_id=user.id, limit=12)
        memories_text = (
            "\n".join(f"- [{m.category}] {m.content}" for m in memories)
            if memories
            else "(none yet)"
        )
        history = await user_service.get_recent_messages(
            session, user_id=user.id, conversation_id=conv.id, limit=14
        )

        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": self._build_system_prompt(
                    tz_name=prefs.timezone,
                    language=prefs.language,
                    memories_text=memories_text,
                ),
            }
        ]
        for msg in history:
            if msg.role in ("user", "assistant"):
                messages.append({"role": msg.role, "content": msg.content})

        settings = get_settings()
        pending_list: list[PendingConfirmation] = []
        tools_used: list[str] = []
        final_reply = "Done."

        for _ in range(5):
            response = await client.chat.completions.create(
                model=settings.openai_model,
                messages=messages,
                tools=TOOLS_SCHEMA,
                tool_choice="auto",
                temperature=0.3,
            )
            choice = response.choices[0].message
            tool_calls = getattr(choice, "tool_calls", None)

            if not tool_calls:
                final_reply = choice.content or "I'm ready to help."
                break

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": choice.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in tool_calls
                ],
            }
            messages.append(assistant_msg)

            for tc in tool_calls:
                t_name = tc.function.name
                tools_used.append(t_name)
                try:
                    t_args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    t_args = {}

                result_dict, pending = await execute_tool_call(
                    session,
                    user_id=user.id,
                    tz_name=prefs.timezone,
                    weather_city=prefs.weather_city,
                    tool_name=t_name,
                    arguments=t_args,
                )
                if pending is not None:
                    pending_list.append(pending)

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(result_dict, default=str),
                    }
                )

        await user_service.append_message(
            session,
            user_id=user.id,
            conversation_id=conv.id,
            role="assistant",
            content=final_reply,
        )
        return OrchestratorResult(
            reply_text=final_reply,
            pending_confirmations=pending_list,
            tools_used=tools_used,
        )
