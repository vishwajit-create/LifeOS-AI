"""Controlled AI tool schemas, permission-gated execution, and confirmation fulfillment."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.personal_agent import build_daily_overview_data
from app.database.models import PendingConfirmation
from app.security.permissions import (
    PermissionTier,
    check_tool_permission,
    create_pending_confirmation,
    log_agent_action,
    resolve_pending_confirmation,
)
from app.services import (
    calendar_service,
    dev_service,
    finance_service,
    monitoring_service,
    reminder_service,
    study_service,
    task_service,
    user_service,
)
from app.services.timezone_utils import format_user_dt, parse_user_datetime


def _tool_def(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required or [],
            },
        },
    }


TOOLS_SCHEMA: list[dict] = [
    _tool_def(
        "get_daily_overview",
        "Get today's reminders, pending tasks, calendar events, exams, dev tasks, finances, and weather.",
        {"include_weather": {"type": "boolean", "default": False}},
    ),
    _tool_def(
        "save_memory",
        "Save a personal preference, project detail, or important fact to long-term memory.",
        {
            "content": {"type": "string"},
            "category": {"type": "string", "default": "general"},
            "key": {"type": "string"},
        },
        ["content"],
    ),
    _tool_def(
        "search_memories",
        "Search saved user memories by keyword.",
        {"query": {"type": "string"}},
    ),
    _tool_def(
        "delete_memory",
        "Delete a saved memory by ID (requires user confirmation).",
        {"memory_id": {"type": "integer"}},
        ["memory_id"],
    ),
    _tool_def(
        "create_task",
        "Create a personal task with optional priority and ISO/human due datetime.",
        {
            "title": {"type": "string"},
            "priority": {"type": "string", "enum": ["low", "medium", "high", "urgent"]},
            "due_at": {"type": "string", "description": "ISO datetime or 'YYYY-MM-DD HH:MM' in user timezone"},
            "category": {"type": "string"},
        },
        ["title"],
    ),
    _tool_def(
        "list_tasks",
        "List personal tasks filtered by status.",
        {"status": {"type": "string", "enum": ["pending", "in_progress", "completed", "all"]}},
    ),
    _tool_def(
        "update_task",
        "Update a task's title, priority, status, or due time.",
        {
            "task_id": {"type": "integer"},
            "title": {"type": "string"},
            "priority": {"type": "string"},
            "status": {"type": "string"},
            "due_at": {"type": "string"},
        },
        ["task_id"],
    ),
    _tool_def(
        "complete_task",
        "Mark a personal task as completed.",
        {"task_id": {"type": "integer"}},
        ["task_id"],
    ),
    _tool_def(
        "delete_task",
        "Delete a personal task by ID (requires user confirmation).",
        {"task_id": {"type": "integer"}},
        ["task_id"],
    ),
    _tool_def(
        "add_subject",
        "Add an academic subject for the Study Assistant.",
        {"name": {"type": "string"}, "code": {"type": "string"}, "target_hours": {"type": "integer"}},
        ["name"],
    ),
    _tool_def(
        "add_chapter",
        "Add a chapter to a subject (by subject_name).",
        {"subject_name": {"type": "string"}, "title": {"type": "string"}},
        ["subject_name", "title"],
    ),
    _tool_def(
        "complete_chapter",
        "Mark a study chapter completed by chapter_id.",
        {"chapter_id": {"type": "integer"}},
        ["chapter_id"],
    ),
    _tool_def(
        "list_study_progress",
        "Get subject and chapter completion progress.",
        {"subject_name": {"type": "string"}},
    ),
    _tool_def(
        "save_study_note",
        "Save a study note or important exam question.",
        {"title": {"type": "string"}, "content": {"type": "string"}, "subject_name": {"type": "string"}},
        ["title", "content"],
    ),
    _tool_def(
        "add_exam",
        "Schedule an upcoming exam date.",
        {"title": {"type": "string"}, "exam_at": {"type": "string"}, "subject_name": {"type": "string"}},
        ["title", "exam_at"],
    ),
    _tool_def(
        "generate_study_plan",
        "Generate a multi-day study timetable from unfinished chapters.",
        {"subject_name": {"type": "string"}, "days": {"type": "integer", "default": 7}},
    ),
    _tool_def(
        "add_project",
        "Register or update a software development project.",
        {
            "name": {"type": "string"},
            "deployment_url": {"type": "string"},
            "repo_url": {"type": "string"},
            "description": {"type": "string"},
        },
        ["name"],
    ),
    _tool_def(
        "add_project_task",
        "Add a development task under a project.",
        {"project_name": {"type": "string"}, "title": {"type": "string"}, "priority": {"type": "string"}},
        ["project_name", "title"],
    ),
    _tool_def(
        "list_projects",
        "List registered software projects.",
        {},
    ),
    _tool_def(
        "list_project_tasks",
        "List pending development tasks.",
        {"project_name": {"type": "string"}},
    ),
    _tool_def(
        "save_project_error",
        "Save an error log or debugging note to a project.",
        {"project_name": {"type": "string"}, "error_text": {"type": "string"}},
        ["project_name", "error_text"],
    ),
    _tool_def(
        "add_monitored_service",
        "Register a website or API health endpoint for uptime monitoring.",
        {"name": {"type": "string"}, "url": {"type": "string"}, "interval_seconds": {"type": "integer"}},
        ["name", "url"],
    ),
    _tool_def(
        "check_service_health",
        "Check uptime status of monitored websites/APIs right now.",
        {"service_name": {"type": "string"}},
    ),
    _tool_def(
        "fetch_github_repo",
        "Fetch read-only metadata for a GitHub repository (owner/repo).",
        {"owner_repo": {"type": "string"}},
        ["owner_repo"],
    ),
    _tool_def(
        "record_expense",
        "Record a financial expense.",
        {
            "amount": {"type": "number"},
            "category": {"type": "string"},
            "description": {"type": "string"},
        },
        ["amount", "category"],
    ),
    _tool_def(
        "record_income",
        "Record financial income.",
        {"amount": {"type": "number"}, "source": {"type": "string"}, "description": {"type": "string"}},
        ["amount", "source"],
    ),
    _tool_def(
        "record_lent_borrowed",
        "Record money lent to or borrowed from someone.",
        {
            "direction": {"type": "string", "enum": ["lent", "borrowed"]},
            "person_name": {"type": "string"},
            "amount": {"type": "number"},
            "note": {"type": "string"},
        },
        ["direction", "person_name", "amount"],
    ),
    _tool_def(
        "settle_lent_borrowed",
        "Mark a lent/borrowed record as settled (requires confirmation).",
        {"record_id": {"type": "integer"}},
        ["record_id"],
    ),
    _tool_def(
        "set_budget",
        "Set monthly spending budget for a category or overall.",
        {"limit_amount": {"type": "number"}, "category": {"type": "string", "default": "overall"}},
        ["limit_amount"],
    ),
    _tool_def(
        "update_expense",
        "Update an existing expense (requires confirmation).",
        {"expense_id": {"type": "integer"}, "amount": {"type": "number"}, "category": {"type": "string"}},
        ["expense_id"],
    ),
    _tool_def(
        "delete_expense",
        "Delete an existing expense (requires confirmation).",
        {"expense_id": {"type": "integer"}},
        ["expense_id"],
    ),
    _tool_def(
        "get_balance_report",
        "Get current net balance, monthly income/expense, and open lent/borrowed summary.",
        {},
    ),
    _tool_def(
        "get_monthly_report",
        "Get monthly expense breakdown by category and budgets.",
        {"month": {"type": "string", "description": "YYYY-MM"}},
    ),
    _tool_def(
        "create_reminder",
        "Create a one-time or recurring reminder in the user's timezone.",
        {
            "title": {"type": "string"},
            "remind_at": {"type": "string", "description": "ISO datetime or 'YYYY-MM-DD HH:MM' in user timezone"},
            "schedule_type": {"type": "string", "enum": ["once", "daily", "weekly", "cron"]},
            "cron_expr": {"type": "string"},
            "requires_checkin": {"type": "boolean", "default": False},
        },
        ["title", "remind_at"],
    ),
    _tool_def(
        "list_reminders",
        "List active reminders.",
        {},
    ),
    _tool_def(
        "cancel_reminder",
        "Cancel an active reminder by ID (requires confirmation).",
        {"reminder_id": {"type": "integer"}},
        ["reminder_id"],
    ),
    _tool_def(
        "create_calendar_event",
        "Create a calendar event, assignment deadline, or birthday.",
        {
            "title": {"type": "string"},
            "start_at": {"type": "string"},
            "event_type": {"type": "string", "enum": ["event", "deadline", "exam", "birthday"]},
            "description": {"type": "string"},
        },
        ["title", "start_at"],
    ),
    _tool_def(
        "list_calendar_events",
        "List upcoming calendar events.",
        {"days_ahead": {"type": "integer", "default": 7}},
    ),
    _tool_def(
        "delete_calendar_event",
        "Delete a calendar event by ID (requires confirmation).",
        {"event_id": {"type": "integer"}},
        ["event_id"],
    ),
]


def _confirmation_summary(tool_name: str, args: dict[str, Any]) -> str:
    return f"Approve action `{tool_name}` with parameters: {args}?"


async def execute_tool_call(
    session: AsyncSession,
    *,
    user_id: int,
    tz_name: str,
    weather_city: str | None,
    tool_name: str,
    arguments: dict[str, Any],
    agent_name: str = "orchestrator",
) -> tuple[dict[str, Any], PendingConfirmation | None]:
    """Validate permissions, execute safe tool or stage confirmation, and audit log."""
    tier = check_tool_permission(tool_name)
    if tier == PermissionTier.FORBIDDEN:
        await log_agent_action(
            session,
            user_id=user_id,
            agent_name=agent_name,
            tool_name=tool_name,
            arguments=arguments,
            status="blocked",
            result_summary="Tool is not permitted or does not exist.",
        )
        return {"error": f"Action '{tool_name}' is not permitted."}, None

    if tier == PermissionTier.CONFIRM_REQUIRED:
        summary = _confirmation_summary(tool_name, arguments)
        pending = await create_pending_confirmation(
            session,
            user_id=user_id,
            action_type=tool_name,
            payload=arguments,
            summary=summary,
        )
        await log_agent_action(
            session,
            user_id=user_id,
            agent_name=agent_name,
            tool_name=tool_name,
            arguments=arguments,
            status="pending_confirmation",
            result_summary=f"Confirmation #{pending.id} created",
        )
        return {
            "status": "confirmation_required",
            "confirmation_id": pending.id,
            "summary": summary,
        }, pending

    try:
        result = await _dispatch_tool(
            session,
            user_id=user_id,
            tz_name=tz_name,
            weather_city=weather_city,
            tool_name=tool_name,
            arguments=arguments,
        )
        await log_agent_action(
            session,
            user_id=user_id,
            agent_name=agent_name,
            tool_name=tool_name,
            arguments=arguments,
            status="executed",
            result_summary=str(result)[:1000],
        )
        return result, None
    except Exception as exc:
        await log_agent_action(
            session,
            user_id=user_id,
            agent_name=agent_name,
            tool_name=tool_name,
            arguments=arguments,
            status="failed",
            result_summary=str(exc),
        )
        return {"error": str(exc)}, None


async def execute_confirmed_action(
    session: AsyncSession,
    *,
    user_id: int,
    confirmation_id: int,
    tz_name: str,
    weather_city: str | None = None,
) -> dict[str, Any]:
    """Execute a previously staged confirmation after explicit user approval."""
    pending = await resolve_pending_confirmation(
        session, user_id=user_id, confirmation_id=confirmation_id, decision="approved"
    )
    if pending is None or pending.status != "approved":
        return {"error": "Confirmation not found or already resolved/expired."}

    result = await _dispatch_tool(
        session,
        user_id=user_id,
        tz_name=tz_name,
        weather_city=weather_city,
        tool_name=pending.action_type,
        arguments=pending.payload_json,
    )
    await log_agent_action(
        session,
        user_id=user_id,
        agent_name="confirmation_gate",
        tool_name=pending.action_type,
        arguments=pending.payload_json,
        status="executed",
        result_summary=f"Confirmed #{confirmation_id}: {result}",
    )
    return {"status": "approved", "action": pending.action_type, "result": result}


async def _dispatch_tool(
    session: AsyncSession,
    *,
    user_id: int,
    tz_name: str,
    weather_city: str | None,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Internal dispatcher for validated tool calls."""
    if tool_name == "get_daily_overview":
        return await build_daily_overview_data(
            session,
            user_id=user_id,
            tz_name=tz_name,
            weather_city=weather_city,
            include_weather=bool(arguments.get("include_weather", False)),
        )

    if tool_name == "save_memory":
        mem = await user_service.save_memory(
            session,
            user_id=user_id,
            content=arguments["content"],
            category=arguments.get("category", "general"),
            key=arguments.get("key"),
        )
        return {"memory_id": mem.id, "content": mem.content, "category": mem.category}

    if tool_name == "search_memories":
        mems = await user_service.search_memories(
            session, user_id=user_id, query=arguments.get("query")
        )
        return {
            "memories": [
                {"id": m.id, "category": m.category, "key": m.key, "content": m.content}
                for m in mems
            ]
        }

    if tool_name == "delete_memory":
        ok = await user_service.delete_memory(
            session, user_id=user_id, memory_id=int(arguments["memory_id"])
        )
        return {"deleted": ok}

    if tool_name == "create_task":
        due = (
            parse_user_datetime(arguments["due_at"], tz_name)
            if arguments.get("due_at")
            else None
        )
        t = await task_service.create_task(
            session,
            user_id=user_id,
            title=arguments["title"],
            priority=arguments.get("priority", "medium"),
            category=arguments.get("category", "personal"),
            due_at=due,
        )
        return {
            "task_id": t.id,
            "title": t.title,
            "priority": t.priority,
            "due_at": format_user_dt(t.due_at, tz_name),
        }

    if tool_name == "list_tasks":
        tasks = await task_service.list_tasks(
            session, user_id=user_id, status=arguments.get("status", "pending")
        )
        return {
            "tasks": [
                {
                    "id": t.id,
                    "title": t.title,
                    "priority": t.priority,
                    "status": t.status,
                    "due_at": format_user_dt(t.due_at, tz_name),
                }
                for t in tasks
            ]
        }

    if tool_name == "update_task":
        due = (
            parse_user_datetime(arguments["due_at"], tz_name)
            if arguments.get("due_at")
            else None
        )
        t = await task_service.update_task(
            session,
            user_id=user_id,
            task_id=int(arguments["task_id"]),
            title=arguments.get("title"),
            priority=arguments.get("priority"),
            status=arguments.get("status"),
            due_at=due,
        )
        if t is None:
            return {"error": "Task not found"}
        return {"task_id": t.id, "title": t.title, "status": t.status}

    if tool_name == "complete_task":
        t = await task_service.complete_task(
            session, user_id=user_id, task_id=int(arguments["task_id"])
        )
        return {"completed": t is not None, "task_id": arguments["task_id"]}

    if tool_name == "delete_task":
        ok = await task_service.delete_task(
            session, user_id=user_id, task_id=int(arguments["task_id"])
        )
        return {"deleted": ok}

    if tool_name == "add_subject":
        subj = await study_service.add_subject(
            session,
            user_id=user_id,
            name=arguments["name"],
            code=arguments.get("code"),
            target_hours=int(arguments.get("target_hours", 20)),
        )
        return {"subject_id": subj.id, "name": subj.name}

    if tool_name == "add_chapter":
        subj = await study_service.get_subject_by_name(
            session, user_id=user_id, name=arguments["subject_name"]
        )
        if subj is None:
            subj = await study_service.add_subject(
                session, user_id=user_id, name=arguments["subject_name"]
            )
        ch = await study_service.add_chapter(
            session, user_id=user_id, subject_id=subj.id, title=arguments["title"]
        )
        return {"chapter_id": ch.id, "subject": subj.name, "title": ch.title}

    if tool_name == "complete_chapter":
        ch = await study_service.complete_chapter(
            session, user_id=user_id, chapter_id=int(arguments["chapter_id"])
        )
        return {"completed": ch is not None}

    if tool_name == "list_study_progress":
        return {
            "progress": await study_service.get_study_progress(
                session, user_id=user_id, subject_name=arguments.get("subject_name")
            )
        }

    if tool_name == "save_study_note":
        subj = None
        if arguments.get("subject_name"):
            subj = await study_service.get_subject_by_name(
                session, user_id=user_id, name=arguments["subject_name"]
            )
        note = await study_service.save_note(
            session,
            user_id=user_id,
            title=arguments["title"],
            content=arguments["content"],
            subject_id=subj.id if subj else None,
        )
        return {"note_id": note.id, "title": note.title}

    if tool_name == "add_exam":
        subj = None
        if arguments.get("subject_name"):
            subj = await study_service.get_subject_by_name(
                session, user_id=user_id, name=arguments["subject_name"]
            )
        exam_dt = parse_user_datetime(arguments["exam_at"], tz_name)
        ex = await study_service.add_exam(
            session,
            user_id=user_id,
            title=arguments["title"],
            exam_at=exam_dt,
            subject_id=subj.id if subj else None,
        )
        return {"exam_id": ex.id, "title": ex.title, "when": format_user_dt(ex.exam_at, tz_name)}

    if tool_name == "generate_study_plan":
        return await study_service.build_dynamic_study_plan(
            session,
            user_id=user_id,
            subject_name=arguments.get("subject_name"),
            days=int(arguments.get("days", 7)),
            tz_name=tz_name,
        )

    if tool_name == "add_project":
        proj = await dev_service.add_project(
            session,
            user_id=user_id,
            name=arguments["name"],
            deployment_url=arguments.get("deployment_url"),
            repo_url=arguments.get("repo_url"),
            description=arguments.get("description"),
        )
        return {"project_id": proj.id, "name": proj.name, "deployment_url": proj.deployment_url}

    if tool_name == "add_project_task":
        proj = await dev_service.get_project_by_name(
            session, user_id=user_id, name=arguments["project_name"]
        )
        if proj is None:
            proj = await dev_service.add_project(
                session, user_id=user_id, name=arguments["project_name"]
            )
        pt = await dev_service.add_project_task(
            session,
            user_id=user_id,
            project_id=proj.id,
            title=arguments["title"],
            priority=arguments.get("priority", "medium"),
        )
        return {"project_task_id": pt.id, "project": proj.name, "title": pt.title}

    if tool_name == "list_projects":
        projs = await dev_service.list_projects(session, user_id=user_id)
        return {
            "projects": [
                {"id": p.id, "name": p.name, "url": p.deployment_url, "status": p.status}
                for p in projs
            ]
        }

    if tool_name == "list_project_tasks":
        pid = None
        if arguments.get("project_name"):
            proj = await dev_service.get_project_by_name(
                session, user_id=user_id, name=arguments["project_name"]
            )
            if proj:
                pid = proj.id
        pts = await dev_service.list_project_tasks(session, user_id=user_id, project_id=pid)
        return {"tasks": [{"id": t.id, "title": t.title, "priority": t.priority} for t in pts]}

    if tool_name == "save_project_error":
        proj = await dev_service.save_project_error_note(
            session,
            user_id=user_id,
            project_name=arguments["project_name"],
            error_text=arguments["error_text"],
        )
        return {"saved": proj is not None, "project": proj.name if proj else None}

    if tool_name == "add_monitored_service":
        svc = await monitoring_service.add_monitored_service(
            session,
            user_id=user_id,
            name=arguments["name"],
            url=arguments["url"],
            interval_seconds=int(arguments.get("interval_seconds", 300)),
        )
        return {"service_id": svc.id, "name": svc.name, "url": svc.url}

    if tool_name == "check_service_health":
        services = await monitoring_service.list_monitored_services(session, user_id=user_id)
        if arguments.get("service_name"):
            needle = arguments["service_name"].lower()
            services = [s for s in services if needle in s.name.lower()]
        results = [await monitoring_service.check_service_health(session, s) for s in services]
        return {"checks": results}

    if tool_name == "fetch_github_repo":
        return await dev_service.fetch_github_repo_info(arguments["owner_repo"])

    if tool_name == "record_expense":
        return await finance_service.record_expense(
            session,
            user_id=user_id,
            amount=arguments["amount"],
            category=arguments["category"],
            description=arguments.get("description"),
            tz_name=tz_name,
        )

    if tool_name == "record_income":
        return await finance_service.record_income(
            session,
            user_id=user_id,
            amount=arguments["amount"],
            source=arguments["source"],
            description=arguments.get("description"),
        )

    if tool_name == "record_lent_borrowed":
        rec = await finance_service.record_lent_borrowed(
            session,
            user_id=user_id,
            direction=arguments["direction"],
            person_name=arguments["person_name"],
            amount=arguments["amount"],
            note=arguments.get("note"),
        )
        return {"record_id": rec.id, "direction": rec.direction, "person": rec.person_name, "amount": str(rec.amount)}

    if tool_name == "settle_lent_borrowed":
        rec = await finance_service.settle_lent_borrowed(
            session, user_id=user_id, record_id=int(arguments["record_id"])
        )
        return {"settled": rec is not None}

    if tool_name == "set_budget":
        b = await finance_service.set_budget(
            session,
            user_id=user_id,
            limit_amount=arguments["limit_amount"],
            category=arguments.get("category", "overall"),
            tz_name=tz_name,
        )
        return {"budget_id": b.id, "month": b.month, "category": b.category, "limit": str(b.limit_amount)}

    if tool_name == "update_expense":
        exp = await finance_service.update_expense(
            session,
            user_id=user_id,
            expense_id=int(arguments["expense_id"]),
            amount=arguments.get("amount"),
            category=arguments.get("category"),
        )
        return {"updated": exp is not None}

    if tool_name == "delete_expense":
        ok = await finance_service.delete_expense(
            session, user_id=user_id, expense_id=int(arguments["expense_id"])
        )
        return {"deleted": ok}

    if tool_name == "get_balance_report":
        return await finance_service.get_balance_summary(
            session, user_id=user_id, tz_name=tz_name
        )

    if tool_name == "get_monthly_report":
        return await finance_service.get_monthly_report(
            session, user_id=user_id, month=arguments.get("month"), tz_name=tz_name
        )

    if tool_name == "create_reminder":
        dt = parse_user_datetime(arguments["remind_at"], tz_name)
        rem = await reminder_service.create_reminder(
            session,
            user_id=user_id,
            title=arguments["title"],
            remind_at=dt,
            schedule_type=arguments.get("schedule_type", "once"),
            cron_expr=arguments.get("cron_expr"),
            timezone=tz_name,
            requires_checkin=bool(arguments.get("requires_checkin", False)),
        )
        return {
            "reminder_id": rem.id,
            "title": rem.title,
            "schedule_type": rem.schedule_type,
            "when": format_user_dt(rem.next_run_at, tz_name),
        }

    if tool_name == "list_reminders":
        rems = await reminder_service.list_reminders(session, user_id=user_id)
        return {
            "reminders": [
                {
                    "id": r.id,
                    "title": r.title,
                    "schedule_type": r.schedule_type,
                    "when": format_user_dt(r.next_run_at, tz_name),
                }
                for r in rems
            ]
        }

    if tool_name == "cancel_reminder":
        rem = await reminder_service.cancel_reminder(
            session, user_id=user_id, reminder_id=int(arguments["reminder_id"])
        )
        return {"cancelled": rem is not None}

    if tool_name == "create_calendar_event":
        dt = parse_user_datetime(arguments["start_at"], tz_name)
        ev = await calendar_service.create_calendar_event(
            session,
            user_id=user_id,
            title=arguments["title"],
            start_at=dt,
            event_type=arguments.get("event_type", "event"),
            description=arguments.get("description"),
        )
        return {"event_id": ev.id, "title": ev.title, "when": format_user_dt(ev.start_at, tz_name)}

    if tool_name == "list_calendar_events":
        evs = await calendar_service.list_calendar_events(
            session,
            user_id=user_id,
            days_ahead=int(arguments.get("days_ahead", 7)),
            tz_name=tz_name,
        )
        return {
            "events": [
                {
                    "id": e.id,
                    "title": e.title,
                    "type": e.event_type,
                    "when": format_user_dt(e.start_at, tz_name),
                }
                for e in evs
            ]
        }

    if tool_name == "delete_calendar_event":
        ok = await calendar_service.delete_calendar_event(
            session, user_id=user_id, event_id=int(arguments["event_id"])
        )
        return {"deleted": ok}

    if tool_name == "delete_all_user_data":
        return await user_service.delete_all_user_data(session, user_id=user_id)

    raise ValueError(f"Unhandled tool: {tool_name}")
